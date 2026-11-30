"""API router for Service operations."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.crud.services import service_crud
from app.schemas.service import ServiceCreate, ServiceResponse, ServiceUpdate

router = APIRouter(prefix="/services", tags=["Services"])


@router.post(
    "/",
    response_model=ServiceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new service",
)
async def create_service(
    service_in: ServiceCreate,
    db: AsyncSession = Depends(get_db),
) -> ServiceResponse:
    """Create a new service."""
    service = await service_crud.create(db, obj_in=service_in)
    return service


@router.get(
    "/",
    response_model=list[ServiceResponse],
    summary="List all services",
)
async def list_services(
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum number of records to return"),
    provider_id: int | None = Query(None, description="Filter by provider ID"),
    db: AsyncSession = Depends(get_db),
) -> list[ServiceResponse]:
    """Get all services with pagination."""
    if provider_id is not None:
        services = await service_crud.get_by_provider(db, provider_id, skip=skip, limit=limit)
    else:
        services = await service_crud.get_multi(db, skip=skip, limit=limit)
    return services


@router.get(
    "/{service_id}",
    response_model=ServiceResponse,
    summary="Get a service by ID",
)
async def get_service(
    service_id: int,
    db: AsyncSession = Depends(get_db),
) -> ServiceResponse:
    """Get a service by ID."""
    service = await service_crud.get(db, service_id)
    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found",
        )
    return service


@router.patch(
    "/{service_id}",
    response_model=ServiceResponse,
    summary="Update a service",
)
async def update_service(
    service_id: int,
    service_in: ServiceUpdate,
    db: AsyncSession = Depends(get_db),
) -> ServiceResponse:
    """Update a service."""
    service = await service_crud.get(db, service_id)
    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found",
        )
    service = await service_crud.update(db, db_obj=service, obj_in=service_in)
    return service


@router.delete(
    "/{service_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a service",
)
async def delete_service(
    service_id: int,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a service."""
    service = await service_crud.remove(db, id=service_id)
    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found",
        )