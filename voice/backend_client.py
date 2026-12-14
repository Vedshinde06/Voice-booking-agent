"""HTTP client for calling the backend /agent/chat endpoint."""

import logging
import time
from dataclasses import dataclass

import httpx

try:  # imported as voice.backend_client in the container
    from .fingerprint import fingerprint
except ImportError:  # imported as top-level backend_client (pythonpath=voice)
    from fingerprint import fingerprint

logger = logging.getLogger(__name__)

BUSY_TEXT = "Sorry, I'm a little busy right now. Could you say that again in a moment?"
ERROR_TEXT = "Sorry, something went wrong on my side. Could you say that again?"
LIMIT_TEXT = "Sorry, the demo has reached its daily limit. Please try again tomorrow."
# The backend answers /agent/warmup with 202 at once; anything slower is not worth waiting for
WARMUP_TIMEOUT_SECONDS = 5.0


@dataclass
class BackendReply:
    """One backend turn: the reply text and whether the call should end after it."""
    text: str
    end_call: bool = False


@dataclass
class BackendClient:
    base_url: str
    timeout: float
    internal_api_key: str = ""
    _client: httpx.AsyncClient | None = None

    def __post_init__(self):
        # Env values often carry a stray newline or space; a blank key means "no key".
        self.internal_api_key = (self.internal_api_key or "").strip()
        if self._client is None:
            headers = {}
            if self.internal_api_key:
                headers["X-Internal-Key"] = self.internal_api_key
            self._client = httpx.AsyncClient(timeout=self.timeout, headers=headers)

    @classmethod
    def for_test(cls, base_url: str, timeout: float, client: httpx.AsyncClient, internal_api_key: str = "") -> "BackendClient":
        """Create a BackendClient with a pre-configured test client."""
        obj = cls(base_url=base_url, timeout=timeout, internal_api_key=internal_api_key, _client=client)
        # Ensure headers are set on the test client (using the stripped key)
        if obj.internal_api_key:
            client.headers["X-Internal-Key"] = obj.internal_api_key
        return obj

    async def wake(self) -> None:
        """GET /health with a 90 s timeout to wake a sleeping host. Never raises."""
        url = f"{self.base_url.rstrip('/')}/health"
        start = time.monotonic()
        try:
            resp = await self._client.get(url, timeout=90.0)
            latency_ms = (time.monotonic() - start) * 1000
            logger.info("wake: status=%d latency_ms=%.0f", resp.status_code, latency_ms)
        except Exception:
            pass

    async def warmup(self, timeout: float = WARMUP_TIMEOUT_SECONDS) -> None:
        """POST /agent/warmup (backend warms the model in the background). Never raises.

        Logs only the status and latency; failures log nothing.
        """
        url = f"{self.base_url.rstrip('/')}/agent/warmup"
        start = time.monotonic()
        try:
            resp = await self._client.post(url, timeout=timeout)
            latency_ms = (time.monotonic() - start) * 1000
            logger.info("warmup request: status=%d latency_ms=%.0f", resp.status_code, latency_ms)
        except Exception:
            pass

    async def chat(self, message: str, session_id: str) -> str:
        """
        POST to {base_url}/agent/chat with JSON {"message": message, "session_id": session_id, "channel": "voice"}.
        Returns the "response" field stripped.
        """
        return (await self.chat_turn(message, session_id)).text

    async def chat_turn(self, message: str, session_id: str) -> "BackendReply":
        """
        Same call as chat(), also returning the backend's end_call flag.
        end_call is True only when the backend sent "end_call": true; a missing
        field (older backend) or any error gives False.
        """
        url = f"{self.base_url.rstrip('/')}/agent/chat"
        payload = {
            "message": message,
            "session_id": session_id,
            "channel": "voice",
        }

        start = time.monotonic()
        try:
            response = await self._client.post(url, json=payload)
            latency_ms = (time.monotonic() - start) * 1000
            logger.info("Backend call: status=%d latency_ms=%.1f session_id=%s", response.status_code, latency_ms, session_id)

            if response.status_code == 200:
                data = response.json()
                reply = data.get("response", "").strip()
                if not reply:
                    return BackendReply(ERROR_TEXT)
                return BackendReply(reply, end_call=data.get("end_call") is True)
            elif response.status_code == 401:
                sent = self._client.headers.get("X-Internal-Key")
                logger.warning("backend 401: key sent %s", fingerprint(sent))
                return BackendReply(ERROR_TEXT)
            elif response.status_code == 503:
                return BackendReply(BUSY_TEXT)
            elif response.status_code == 429:
                # Check detail for daily limit
                try:
                    detail = response.json().get("detail", "")
                except Exception:
                    detail = ""
                if "daily" in detail.lower():
                    return BackendReply(LIMIT_TEXT)
                return BackendReply(BUSY_TEXT)
            else:
                return BackendReply(ERROR_TEXT)
        except httpx.TimeoutException:
            latency_ms = (time.monotonic() - start) * 1000
            logger.warning("Backend call: timeout latency_ms=%.1f session_id=%s", latency_ms, session_id)
            return BackendReply(ERROR_TEXT)
        except httpx.ConnectError:
            latency_ms = (time.monotonic() - start) * 1000
            logger.warning("Backend call: connection error latency_ms=%.1f session_id=%s", latency_ms, session_id)
            return BackendReply(ERROR_TEXT)
        except Exception as e:
            latency_ms = (time.monotonic() - start) * 1000
            logger.warning("Backend call: error=%s latency_ms=%.1f session_id=%s", type(e).__name__, latency_ms, session_id)
            return BackendReply(ERROR_TEXT)
