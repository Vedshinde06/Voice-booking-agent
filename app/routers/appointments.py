"""API router for Appointment operations."""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.crud.appointments import AppointmentBookingError, appointment_crud
from app.models.appointment import AppointmentStatus
from app.schemas.appointment import (
    AppointmentCancel,
    AppointmentCreate,
    AppointmentResponse,
    AppointmentUpdate,
)

router = APIRouter(prefix="/appointments", tags=["Appointments"])


@router.post(
    "/",
    response_model=AppointmentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new appointment with validation",
)
async def create_appointment(
    appointment_in: AppointmentCreate,
    db: AsyncSession = Depends(get_db),
) -> AppointmentResponse:
    """
    Create a new appointment with full booking validation:
    - User exists
    - Provider exists and is active
    - Service belongs to provider
    - Time range is valid
    - Duration matches service duration
    - No overlapping appointments for provider
    """
    try:
        appointment = await appointment_crud.create_with_validation(db, obj_in=appointment_in)
        return appointment
    except AppointmentBookingError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": e.message, "code": e.code},
        )


@router.get(
    "/",
    response_model=list[AppointmentResponse],
    summary="List appointments with filters",
)
async def list_appointments(
    skip: int = Query(0, ge=0, description="Number of records to skip"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum number of records to return"),
    user_id: int | None = Query(None, description="Filter by user ID"),
    provider_id: int | None = Query(None, description="Filter by provider ID"),
    appointment_status: AppointmentStatus | None = Query(None, description="Filter by status"),
    db: AsyncSession = Depends(get_db),
) -> list[AppointmentResponse]:
    """Get appointments with optional filters."""
    appointments = await appointment_crud.get_multi(
        db,
        skip=skip,
        limit=limit,
        user_id=user_id,
        provider_id=provider_id,
        status=appointment_status,
    )
    return appointments


@router.get(
    "/{appointment_id}",
    response_model=AppointmentResponse,
    summary="Get an appointment by ID",
)
async def get_appointment(
    appointment_id: int,
    db: AsyncSession = Depends(get_db),
) -> AppointmentResponse:
    """Get an appointment by ID."""
    appointment = await appointment_crud.get(db, appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )
    return appointment


@router.patch(
    "/{appointment_id}",
    response_model=AppointmentResponse,
    summary="Update an appointment",
)
async def update_appointment(
    appointment_id: int,
    appointment_in: AppointmentUpdate,
    db: AsyncSession = Depends(get_db),
) -> AppointmentResponse:
    """Update an appointment."""
    appointment = await appointment_crud.get(db, appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )

    # If updating time or provider/service, re-validate
    if any([
        appointment_in.start_time is not None,
        appointment_in.end_time is not None,
        appointment_in.provider_id is not None,
        appointment_in.service_id is not None,
    ]):
        # Get the values to validate (use existing if not provided)
        user_id = appointment_in.user_id or appointment.user_id
        provider_id = appointment_in.provider_id or appointment.provider_id
        service_id = appointment_in.service_id or appointment.service_id
        start_time = appointment_in.start_time or appointment.start_time
        end_time = appointment_in.end_time or appointment.end_time

        # Re-validate the booking
        try:
            await appointment_crud.validate_booking(
                db,
                user_id=user_id,
                provider_id=provider_id,
                service_id=service_id,
                start_time=start_time,
                end_time=end_time,
            )
        except AppointmentBookingError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"message": e.message, "code": e.code},
            )

    appointment = await appointment_crud.update(db, db_obj=appointment, obj_in=appointment_in)
    return appointment


@router.patch(
    "/{appointment_id}/cancel",
    response_model=AppointmentResponse,
    summary="Cancel an appointment",
)
async def cancel_appointment(
    appointment_id: int,
    cancel_in: AppointmentCancel,
    db: AsyncSession = Depends(get_db),
) -> AppointmentResponse:
    """Cancel an appointment by updating its status to CANCELLED."""
    try:
        appointment = await appointment_crud.cancel(db, appointment_id=appointment_id, reason=cancel_in.reason)
        if not appointment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Appointment not found",
            )
        return appointment
    except AppointmentBookingError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": e.message, "code": e.code},
        )


@router.delete(
    "/{appointment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an appointment (hard delete - use cancel instead)",
)
async def delete_appointment(
    appointment_id: int,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Hard delete an appointment. Prefer using PATCH /{id}/cancel instead."""
    appointment = await appointment_crud.remove(db, id=appointment_id)
    if not appointment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Appointment not found",
        )