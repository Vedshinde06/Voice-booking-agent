"""CRUD operations for Service model."""
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.base import CRUDBase
from app.models.service import Service
from app.schemas.service import ServiceCreate, ServiceUpdate


class CRUDService(CRUDBase[Service, ServiceCreate, ServiceUpdate]):
    """CRUD operations for Service."""

    async def get_by_provider(
        self,
        db: AsyncSession,
        provider_id: int,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[Service]:
        """Get services by provider ID."""
        result = await db.execute(
            select(Service)
            .where(Service.provider_id == provider_id)
            .order_by(Service.name)
            .offset(skip)
            .limit(limit)
        )
        return result.scalars().all()

    async def get_multi(
        self,
        db: AsyncSession,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> Sequence[Service]:
        """Get multiple services with pagination."""
        result = await db.execute(
            select(Service).order_by(Service.created_at.desc()).offset(skip).limit(limit)
        )
        return result.scalars().all()


service_crud = CRUDService(Service)