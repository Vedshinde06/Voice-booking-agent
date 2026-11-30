"""CRUD operations for Provider model."""
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.base import CRUDBase
from app.models.provider import Provider
from app.schemas.provider import ProviderCreate, ProviderUpdate


class CRUDProvider(CRUDBase[Provider, ProviderCreate, ProviderUpdate]):
    """CRUD operations for Provider."""

    async def get_by_email(self, db: AsyncSession, email: str) -> Provider | None:
        """Get provider by email."""
        result = await db.execute(select(Provider).where(Provider.email == email))
        return result.scalar_one_or_none()

    async def get_active(self, db: AsyncSession) -> Sequence[Provider]:
        """Get all active providers."""
        result = await db.execute(
            select(Provider).where(Provider.is_active == True).order_by(Provider.name)
        )
        return result.scalars().all()

    async def get_multi(
        self,
        db: AsyncSession,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[Provider]:
        """Get multiple providers with pagination."""
        result = await db.execute(
            select(Provider).order_by(Provider.created_at.desc()).offset(skip).limit(limit)
        )
        return result.scalars().all()


provider_crud = CRUDProvider(Provider)