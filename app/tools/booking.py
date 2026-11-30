"""
Booking management tools for the Appointment Agent.

Calls the FastAPI backend POST /appointments endpoint.
Re-checks availability before creating the appointment.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.http_client import get_http_client, BackendAPIError
from app.observability.logging_config import get_logger
from app.schemas.booking import AvailabilityRequest, AvailabilityResponse, BookingRequest, BookingResponse
from app.tools.availability import check_availability as check_availability_tool

logger = get_logger(__name__)

IST = ZoneInfo("Asia/Kolkata")


async def check_availability_before_booking(
    provider_id: int,
    service_id: int,
    start_time: datetime,
) -> bool:
    """
    Re-check availability for a specific time slot before booking.

    This prevents race conditions where a slot becomes unavailable
    between the user selecting it and the booking being created.

    Args:
        provider_id: Provider ID
        service_id: Service ID
        start_time: Desired appointment start time (timezone-aware)

    Returns:
        True if the slot is still available, False otherwise
    """
    # Convert to date in IST for the availability check
    check_date = start_time.astimezone(IST).date()

    request = AvailabilityRequest(
        provider_id=provider_id,
        service_id=service_id,
        date=check_date,  # Uses alias 'date'
    )

    try:
        response = await check_availability_tool(request)
        # Check if the specific time slot is still in available slots
        slot_start_str = start_time.astimezone(IST).strftime("%H:%M")
        for slot in response.slots:
            if slot.start_time == slot_start_str:
                return True
        return False
    except BackendAPIError:
        # If availability check fails, log and allow booking to try (backend will validate)
        logger.warning(f"Pre-booking availability check failed for provider={provider_id}, service={service_id}")
        return True


async def create_booking(request: BookingRequest) -> BookingResponse:
    """
    Create a new booking by calling the backend API.

    Re-checks availability before creating to prevent race conditions.

    Args:
        request: BookingRequest with booking details

    Returns:
        BookingResponse with booking confirmation

    Raises:
        BackendAPIError: If the backend API returns an error
    """
    logger.info(f"Creating booking: user={request.user_id}, provider={request.provider_id}, service={request.service_id}")

    # Re-check availability before booking (race condition prevention)
    is_available = await check_availability_before_booking(
        provider_id=request.provider_id,
        service_id=request.service_id,
        start_time=request.start_time,
    )

    if not is_available:
        raise BackendAPIError(
            409,
            "Selected time slot is no longer available. Please choose another slot."
        )

    async with get_http_client() as client:
        # Backend expects ISO format datetime strings
        payload = {
            "user_id": request.user_id,
            "provider_id": request.provider_id,
            "service_id": request.service_id,
            "start_time": request.start_time.isoformat(),
            "end_time": request.end_time.isoformat(),
        }
        if request.notes:
            payload["notes"] = request.notes

        response = await client.post("/appointments/", json=payload)

    if response.is_success:
        data = response.json()
        logger.info(f"Booking created: appointment_id={data.get('id')}")
        return BookingResponse(**data)

    # Handle error responses
    try:
        error_detail = response.json().get("detail", response.text)
    except Exception:
        error_detail = response.text

    logger.error(f"Booking creation failed: {response.status_code} - {error_detail}")
    raise BackendAPIError(response.status_code, error_detail)


async def cancel_booking(appointment_id: int, reason: str | None = None) -> BookingResponse:
    """
    Cancel an existing booking by calling the backend API.

    Args:
        appointment_id: ID of the appointment to cancel
        reason: Optional cancellation reason

    Returns:
        BookingResponse with cancellation confirmation

    Raises:
        BackendAPIError: If the backend API returns an error
    """
    logger.info(f"Cancelling booking: appointment_id={appointment_id}")

    async with get_http_client() as client:
        payload = {"reason": reason} if reason else {}
        response = await client.patch(f"/appointments/{appointment_id}/cancel", json=payload)

    if response.is_success:
        data = response.json()
        logger.info(f"Booking cancelled: appointment_id={appointment_id}")
        return BookingResponse(**data)

    try:
        error_detail = response.json().get("detail", response.text)
    except Exception:
        error_detail = response.text

    logger.error(f"Booking cancellation failed: {response.status_code} - {error_detail}")
    raise BackendAPIError(response.status_code, error_detail)