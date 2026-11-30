"""
API router for Availability operations.
"""
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.provider import Provider
from app.models.service import Service
from app.schemas.availability import AvailabilityRequest, AvailabilityResponse
from app.services.availability import availability_service

router = APIRouter(prefix="/availability", tags=["Availability"])


@router.get(
    "/",
    response_model=AvailabilityResponse,
    summary="Get available appointment slots",
)
async def get_availability(
    provider_id: int = Query(..., ge=1, description="Provider ID"),
    service_id: int = Query(..., ge=1, description="Service ID"),
    date: str = Query(..., description="Date in YYYY-MM-DD format"),
    db: AsyncSession = Depends(get_db),
) -> AvailabilityResponse:
    """
    Get available appointment slots for a provider, service, and date.

    Returns slots in IST timezone (Asia/Kolkata).
    Working hours: 9:00 AM - 7:00 PM IST
    Slot interval: 30 minutes
    """
    # Parse date
    try:
        target_date = datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid date format. Use YYYY-MM-DD.",
        )

    # Validate provider exists
    provider = await db.get(Provider, provider_id)
    if not provider:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Provider not found",
        )
    if not provider.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provider is not active",
        )

    # Validate service exists and belongs to provider
    service = await db.get(Service, service_id)
    if not service:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Service not found",
        )
    if service.provider_id != provider_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Service does not belong to this provider",
        )

    # Get available slots
    try:
        available_slots = await availability_service.get_available_slots(
            db=db,
            provider_id=provider_id,
            service_id=service_id,
            target_date=target_date,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    # Format response
    formatted_slots = availability_service.format_slots_for_response(available_slots)

    return AvailabilityResponse(
        provider_id=provider_id,
        service_id=service_id,
        date=target_date,
        timezone="Asia/Kolkata",
        slots=formatted_slots,
    )