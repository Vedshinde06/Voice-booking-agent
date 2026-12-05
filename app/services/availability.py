"""
Availability calculation service layer.

This module contains the core logic for calculating available appointment slots
based on provider working hours, service duration, and existing appointments.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
import os

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.appointment import Appointment, AppointmentStatus
from app.models.service import Service


# Configuration
IST = ZoneInfo("Asia/Kolkata")
DEFAULT_WORK_START = time(9, 0)  # 9:00 AM IST
DEFAULT_WORK_END = time(19, 0)   # 7:00 PM IST
DEFAULT_SLOT_INTERVAL_MINUTES = 30


def _get_now_ist() -> datetime:
    """Current time in Asia/Kolkata. Override via MOCK_NOW_IST env var (ISO format) for tests."""
    mock_str = os.environ.get("MOCK_NOW_IST")
    if mock_str:
        return datetime.fromisoformat(mock_str).replace(tzinfo=IST)
    return datetime.now(IST)


class AvailabilityService:
    """Service for calculating available appointment slots."""

    def __init__(
        self,
        work_start: time = DEFAULT_WORK_START,
        work_end: time = DEFAULT_WORK_END,
        slot_interval_minutes: int = DEFAULT_SLOT_INTERVAL_MINUTES,
        timezone: ZoneInfo = IST,
    ):
        self.work_start = work_start
        self.work_end = work_end
        self.slot_interval = timedelta(minutes=slot_interval_minutes)
        self.timezone = timezone

    def _generate_slots_for_date(
        self,
        target_date: date,
        service_duration_minutes: int,
    ) -> list[datetime]:
        """
        Generate all possible time slots for a given date based on working hours
        and service duration.

        Returns a list of timezone-aware datetime objects representing slot start times.
        """
        slots = []
        service_duration = timedelta(minutes=service_duration_minutes)

        # Create datetime for work start on the target date in IST
        current_slot_start = datetime.combine(target_date, self.work_start, tzinfo=self.timezone)
        work_end_dt = datetime.combine(target_date, self.work_end, tzinfo=self.timezone)

        # Generate slots while there's enough time for the full service duration
        while current_slot_start + service_duration <= work_end_dt:
            slots.append(current_slot_start)
            current_slot_start += self.slot_interval

        return slots

    async def get_available_slots(
        self,
        db: AsyncSession,
        provider_id: int,
        service_id: int,
        target_date: date,
    ) -> list[datetime]:
        """
        Get available appointment slots for a provider, service, and date.

        Returns a list of timezone-aware datetime objects (slot start times in IST).
        """
        # 1. Get service to determine duration
        service = await db.get(Service, service_id)
        if not service:
            raise ValueError(f"Service {service_id} not found")

        # 2. Generate all possible slots for the date
        all_slots = self._generate_slots_for_date(target_date, service.duration_minutes)

        if not all_slots:
            return []

        # 3. Fetch existing appointments for this provider on this date
        # We need appointments that overlap with our working hours
        day_start = datetime.combine(target_date, self.work_start, tzinfo=self.timezone)
        day_end = datetime.combine(target_date, self.work_end, tzinfo=self.timezone)

        existing_query = select(Appointment).where(
            and_(
                Appointment.provider_id == provider_id,
                Appointment.status.in_([AppointmentStatus.PENDING, AppointmentStatus.CONFIRMED]),
                Appointment.start_time < day_end,
                Appointment.end_time > day_start,
            )
        )
        result = await db.execute(existing_query)
        existing_appointments = result.scalars().all()

        # 4. Filter out slots that overlap with existing appointments
        available_slots = []
        for slot_start in all_slots:
            slot_end = slot_start + timedelta(minutes=service.duration_minutes)

            # Check if this slot overlaps with any existing appointment
            is_available = True
            for appt in existing_appointments:
                # Overlap check: slot_start < appt.end_time AND slot_end > appt.start_time
                if slot_start < appt.end_time and slot_end > appt.start_time:
                    is_available = False
                    break

            if is_available:
                available_slots.append(slot_start)

        # 5. Filter out past slots for today's date (same-day booking)
        now = _get_now_ist()
        if target_date == now.date():
            available_slots = [
                s for s in available_slots
                if s > now
            ]

        return available_slots

    def format_slots_for_response(self, slots: list[datetime]) -> list[dict]:
        """Format slots for API response (time strings in HH:MM format)."""
        return [
            {
                "start_time": slot.strftime("%H:%M"),
                "end_time": (slot + timedelta(minutes=30)).strftime("%H:%M"),  # Default 30min display
            }
            for slot in slots
        ]


# Global instance for easy import
availability_service = AvailabilityService()