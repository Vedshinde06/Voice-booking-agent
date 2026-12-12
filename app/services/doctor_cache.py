"""In-memory cache for doctor list with 60-second TTL."""
import asyncio
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select

from app.core.database import get_db_session
from app.models.provider import Provider
from app.models.service import Service
from app.observability.logging_config import get_logger
from app.services.provider_resolver import ordered_providers

logger = get_logger(__name__)

_DOCTOR_PREFIX_RE = re.compile(r"^\s*dr\.?\s+", re.IGNORECASE)
_STANDALONE_DR_RE = re.compile(r"\bdr\b", re.IGNORECASE)
_NON_WORD_RE = re.compile(r"[^\w\s]|_")
_SPACE_RE = re.compile(r"\s+")

# "Dr." / "Dr" followed by 1-2 capitalised words. The capture group excludes
# the honorific so it can be normalised consistently on both sides.
_DR_NAME_PATTERN = re.compile(
    r"\bDr\.?\s+([A-Z][A-Za-z'\u2019-]+(?:\s+[A-Z][A-Za-z'\u2019-]+)?)\b"
)


@dataclass
class DoctorInfo:
    id: int
    name: str
    specialization: str
    service_id: int
    service_name: str


def _doctor_name(doctor: object) -> str:
    """Read a name from a DoctorInfo or dict-style doctor entry."""
    if isinstance(doctor, dict):
        return doctor.get("name", "")
    return getattr(doctor, "name", "")


def _doctor_specialization(doctor: object) -> str:
    """Read a specialization from a DoctorInfo or dict-style doctor entry."""
    if isinstance(doctor, dict):
        return doctor.get("specialization", "")
    return getattr(doctor, "specialization", "")


def normalise_name(value: str) -> str:
    """Normalise a doctor name for comparison.

    Casefolds, removes the "Dr."/"Dr" honorific, strips punctuation and
    markdown characters, and collapses whitespace. This lets variants like
    "**Dr. Priya Shah**", "Dr Priya Shah" and "priya shah" compare equal.
    """
    text = (value or "").casefold()
    text = _DOCTOR_PREFIX_RE.sub("", text)
    text = _NON_WORD_RE.sub(" ", text)
    text = _STANDALONE_DR_RE.sub(" ", text)
    return _SPACE_RE.sub(" ", text).strip()


def extract_doctor_names(text: str) -> list[str]:
    """Extract potential doctor names from text (Dr. + 1-2 capitalised words)."""
    return _DR_NAME_PATTERN.findall(text or "")


def validate_doctor_name(name: str, doctors: Sequence[object]) -> bool:
    """Return True if the name matches a doctor's full, first or last name."""
    normalised = normalise_name(name)
    if not normalised:
        return False

    for doctor in doctors:
        db_name = normalise_name(_doctor_name(doctor))
        if not db_name:
            continue
        parts = db_name.split()
        if normalised == db_name or normalised == parts[0] or normalised == parts[-1]:
            return True
    return False


class DoctorCache:
    """In-memory cache for doctor list with 60-second TTL."""

    _instance: "DoctorCache | None" = None
    _lock = asyncio.Lock()

    def __init__(self):
        self._cache: list[DoctorInfo] | None = None
        self._last_fetch: float = 0
        self._ttl = 60  # seconds

    @classmethod
    async def get_instance(cls) -> "DoctorCache":
        if cls._instance is None:
            async with cls._lock:
                if cls._instance is None:
                    cls._instance = DoctorCache()
        return cls._instance

    def _is_stale(self) -> bool:
        return time.time() - self._last_fetch > self._ttl

    async def _fetch_from_db(self) -> list[DoctorInfo]:
        """Fetch doctors directly from database."""
        async with get_db_session() as session:
            # Fetch active providers with their services
            result = await session.execute(
                select(Provider)
                .where(Provider.is_active == True)
                .order_by(Provider.id)
            )
            providers = result.scalars().all()

            doctors = []
            for provider in providers:
                # Get first service for this provider
                service_result = await session.execute(
                    select(Service)
                    .where(Service.provider_id == provider.id)
                    .order_by(Service.name)
                    .limit(1)
                )
                service = service_result.scalar_one_or_none()

                if service:
                    doctors.append(DoctorInfo(
                        id=provider.id,
                        name=provider.name,
                        specialization=provider.specialization,
                        service_id=service.id,
                        service_name=service.name
                    ))
            return doctors

    async def get_doctors(self) -> list[DoctorInfo]:
        """Get cached doctors, fetching from DB if stale.

        An empty result is never cached. Database errors are logged with the
        exception type and message (never user text) and re-raised.
        """
        if self._cache is not None and not self._is_stale():
            return self._cache

        async with self._lock:
            if self._cache is not None and not self._is_stale():
                return self._cache

            try:
                doctors = await self._fetch_from_db()
            except Exception as e:
                logger.error(
                    "Failed to load doctors from database: %s: %s",
                    type(e).__name__,
                    e,
                )
                raise

            if not doctors:
                logger.warning("Doctor loader returned no doctors; not caching")
                return []

            self._cache = doctors
            self._last_fetch = time.time()
            logger.info("Doctor cache refreshed: %s doctors", len(doctors))
            return self._cache

    def invalidate(self) -> None:
        """Force cache refresh on next access."""
        self._cache = None
        self._last_fetch = 0

    def get_system_prompt_block(self, doctors: Sequence[object] | None = None) -> str:
        """Generate the doctor list block for the system prompt."""
        doctors = ordered_providers(self._cache if doctors is None else doctors)
        if not doctors:
            return ""

        lines = ["DOCTORS (from the database; these are the only doctors that exist):"]
        for position, d in enumerate(doctors, start=1):
            lines.append(
                f"  {position}. {_doctor_name(d)}, "
                f"{_doctor_specialization(d)}, service: {getattr(d, 'service_name', '')}, "
                f"provider_id={getattr(d, 'id', '')}"
            )
        lines.append("Never mention any other doctor, specialty or service. Always use the provider_id value, not the list number.")
        lines.append("The doctor list is above; don't call list_providers unless the caller asks you to refresh it.")
        return "\n".join(lines)

    def get_fallback_text(
        self,
        channel: str,
        doctors: Sequence[object] | None = None,
    ) -> str:
        """Generate fallback text listing the real doctors."""
        doctors = ordered_providers(self._cache if doctors is None else doctors)
        if not doctors:
            return "I can't load our doctors right now. Please try again in a moment."

        if channel == "voice":
            # Flowing sentence for voice
            parts = [
                f"{_doctor_name(d)} for {_doctor_specialization(d)}"
                for d in doctors
            ]
            if len(parts) == 1:
                return f"We have {parts[0]}. Who would you like to see?"
            return f"We have {', '.join(parts[:-1])}, and {parts[-1]}. Who would you like to see?"

        # Clean list for text
        parts = [
            f"{_doctor_name(d)} ({_doctor_specialization(d)})"
            for d in doctors
        ]
        return f"Our doctors are {', '.join(parts)}. Who would you like to see?"


async def get_doctor_cache() -> DoctorCache:
    """Get the singleton doctor cache instance."""
    return await DoctorCache.get_instance()


async def get_doctors() -> list[DoctorInfo]:
    """Shared loader used by the system prompt and the doctor guard."""
    cache = await get_doctor_cache()
    return await cache.get_doctors()
