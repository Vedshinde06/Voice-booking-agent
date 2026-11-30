"""API router for Provider operations."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.crud.providers import provider_crud
from app.schemas.provider import ProviderCreate, ProviderResponse, ProviderUpdate

router = APIRouter(prefix="/providers", tags=["Providers"])


@router.post(
    "/",
    response_model=ProviderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new provider",
)
async def create_provider(
    provider_in: ProviderCreate,
    db: AsyncSession = Depends(get_db),
) -> ProviderResponse:
    """Create a new provider."""
    existing = await provider_crud.get_by_email(db, provider_in.email)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Provider with this email already exists",
        )
    provider = await provider_crud.create(db, obj_in=provider_in)
    return provider


@router.get(
    "/",
    response_model=list[ProviderResponse],
    summary="List all providers",
)
async def list_providers(
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum number of records to return"),
    active_only: bool = Query(False, description="Filter to only active providers"),
    db: AsyncSession = Depends(get_db),
) -> list[ProviderResponse]:
    """Get all providers with pagination."""
    if active_only:
        providers = await provider_crud.get_active(db)
    else:
        providers = await provider_crud.get_multi(db, skip=skip, limit=limit)
    return providers


@router.get(
    "/{provider_id}",
    response_model=ProviderResponse,
    summary="Get a provider by ID",
)
async def get_provider(
    provider_id: int,
    db: AsyncSession = Depends(get_db),
) -> ProviderResponse:
    """Get a provider by ID."""
    provider = await provider_crud.get(db, provider_id)
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Provider not found",
        )
    return provider


@router.patch(
    "/{provider_id}",
    response_model=ProviderResponse,
    summary="Update a provider",
)
async def update_provider(
    provider_id: int,
    provider_in: ProviderUpdate,
    db: AsyncSession = Depends(get_db),
) -> ProviderResponse:
    """Update a provider."""
    provider = await provider_crud.get(db, provider_id)
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Provider not found",
        )

    if provider_in.email and provider_in.email != provider.email:
        existing = await provider_crud.get_by_email(db, provider_in.email)
        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Provider with this email already exists",
            )

    provider = await provider_crud.update(db, db_obj=provider, obj_in=provider_in)
    return provider


@router.delete(
    "/{provider_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a provider",
)
async def delete_provider(
    provider_id: int,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a provider."""
    provider = await provider_crud.remove(db, id=provider_id)
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Provider not found",
        )