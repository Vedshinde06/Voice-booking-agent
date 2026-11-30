"""CRUD operations for Appointment model with booking validation."""
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud.base import CRUDBase
from app.models.appointment import Appointment, AppointmentStatus
from app.models.provider import Provider
from app.models.service import Service
from app.models.user import User
from app.schemas.appointment import (
    AppointmentCreate,
    AppointmentUpdate,
)


class AppointmentBookingError(Exception):
    """Custom exception for appointment booking errors."""
    def __init__(self, message: str, code: str):
        self.message = message
        self.code = code
        super().__init__(message)


class CRUDAppointment(CRUDBase[Appointment, AppointmentCreate, AppointmentUpdate]):
    """CRUD operations for Appointment with booking validation."""

    async def get_multi(
        self,
        db: AsyncSession,
        *,
        skip: int = 0,
        limit: int = 100,
        user_id: int | None = None,
        provider_id: int | None = None,
        status: AppointmentStatus | None = None,
    ) -> Sequence[Appointment]:
        """Get multiple appointments with optional filters."""
        query = select(Appointment).order_by(Appointment.start_time.desc())

        conditions = []
        if user_id is not None:
            conditions.append(Appointment.user_id == user_id)
        if provider_id is not None:
            conditions.append(Appointment.provider_id == provider_id)
        if status is not None:
            conditions.append(Appointment.status == status)

        if conditions:
            query = query.where(and_(*conditions))

        query = query.offset(skip).limit(limit)
        result = await db.execute(query)
        return result.scalars().all()

    async def validate_booking(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        provider_id: int,
        service_id: int,
        start_time: datetime,
        end_time: datetime,
    ) -> tuple[User, Provider, Service]:
        """
        Validate all booking requirements before creating appointment.
        Returns the validated entities.
        """
        # 1. Check if user exists
        user = await db.get(User, user_id)
        if not user:
            raise AppointmentBookingError(
                "User not found",
                "USER_NOT_FOUND"
            )

        # 2. Check if provider exists and is active
        provider = await db.get(Provider, provider_id)
        if not provider:
            raise AppointmentBookingError(
                "Provider not found",
                "PROVIDER_NOT_FOUND"
            )
        if not provider.is_active:
            raise AppointmentBookingError(
                "Provider is not active",
                "PROVIDER_INACTIVE"
            )

        # 3. Check if service exists and belongs to provider
        service = await db.get(Service, service_id)
        if not service:
            raise AppointmentBookingError(
                "Service not found",
                "SERVICE_NOT_FOUND"
            )
        if service.provider_id != provider_id:
            raise AppointmentBookingError(
                "Service does not belong to this provider",
                "SERVICE_PROVIDER_MISMATCH"
            )

        # 4. Check if requested time is valid
        if start_time >= end_time:
            raise AppointmentBookingError(
                "Start time must be before end time",
                "INVALID_TIME_RANGE"
            )

        # 5. Check if appointment duration matches service duration
        duration_minutes = int((end_time - start_time).total_seconds() / 60)
        if duration_minutes != service.duration_minutes:
            raise AppointmentBookingError(
                f"Appointment duration ({duration_minutes} min) must match service duration ({service.duration_minutes} min)",
                "DURATION_MISMATCH"
            )

        # 6. Check for overlapping appointments (provider availability)
        # Using a database-level check with row-level locking for concurrency
        overlap_query = select(Appointment).where(
            and_(
                Appointment.provider_id == provider_id,
                Appointment.status.in_([AppointmentStatus.PENDING, AppointmentStatus.CONFIRMED]),
                or_(
                    and_(
                        Appointment.start_time < end_time,
                        Appointment.end_time > start_time,
                    )
                ),
            )
        )
        # Use FOR UPDATE to lock rows and prevent race conditions
        overlap_query = overlap_query.with_for_update(nowait=True)
        result = await db.execute(overlap_query)
        overlapping = result.scalars().first()

        if overlapping:
            raise AppointmentBookingError(
                "Provider is not available at the requested time (overlapping appointment)",
                "TIME_SLOT_UNAVAILABLE"
            )

        return user, provider, service

    async def create_with_validation(
        self,
        db: AsyncSession,
        *,
        obj_in: AppointmentCreate,
    ) -> Appointment:
        """Create appointment with full validation."""
        # Validate all booking requirements
        await self.validate_booking(
            db,
            user_id=obj_in.user_id,
            provider_id=obj_in.provider_id,
            service_id=obj_in.service_id,
            start_time=obj_in.start_time,
            end_time=obj_in.end_time,
        )

        # Create the appointment
        obj_data = obj_in.model_dump()
        db_obj = Appointment(**obj_data)
        db.add(db_obj)

        try:
            await db.flush()
            await db.refresh(db_obj)
        except IntegrityError as e:
            await db.rollback()
            # Check if it's a unique constraint violation (overlapping appointment)
            if "uq_provider_time_slot" in str(e.orig):
                raise AppointmentBookingError(
                    "Provider is not available at the requested time (overlapping appointment)",
                    "TIME_SLOT_UNAVAILABLE"
                )
            raise

        return db_obj

    async def cancel(
        self,
        db: AsyncSession,
        *,
        appointment_id: int,
        reason: str | None = None,
    ) -> Appointment | None:
        """Cancel an appointment by updating its status."""
        appointment = await self.get(db, appointment_id)
        if not appointment:
            return None

        if appointment.status == AppointmentStatus.CANCELLED:
            raise AppointmentBookingError(
                "Appointment is already cancelled",
                "ALREADY_CANCELLED"
            )

        if appointment.status == AppointmentStatus.COMPLETED:
            raise AppointmentBookingError(
                "Cannot cancel a completed appointment",
                "CANNOT_CANCEL_COMPLETED"
            )

        appointment.status = AppointmentStatus.CANCELLED
        await db.flush()
        await db.refresh(appointment)
        return appointment


appointment_crud = CRUDAppointment(Appointment)