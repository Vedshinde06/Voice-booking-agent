"""
Availability checking tool for the Appointment Agent.

Calls the FastAPI backend GET /availability endpoint.
"""
from app.core.http_client import get_http_client, BackendAPIError
from app.observability.logging_config import get_logger
from app.schemas.booking import AvailabilityRequest, AvailabilityResponse
import httpx

logger = get_logger(__name__)


async def check_availability(request: AvailabilityRequest) -> AvailabilityResponse:
    """
    Check availability for a provider, service, and date by calling the backend API.

    Args:
        request: AvailabilityRequest with provider_id, service_id, check_date

    Returns:
        AvailabilityResponse with available time slots

    Raises:
        BackendAPIError: If the backend API returns an error
    """
    logger.info(f"Checking availability: provider={request.provider_id}, service={request.service_id}, date={request.check_date}")

    async with get_http_client() as client:
        params: httpx.QueryParams = httpx.QueryParams({
            "provider_id": str(request.provider_id),
            "service_id": str(request.service_id),
            "date": request.check_date.isoformat(),
        })
        response = await client.get("/availability/", params=params)

    if response.is_success:
        data = response.json()
        return AvailabilityResponse(**data)

    # Handle error responses
    try:
        error_detail = response.json().get("detail", response.text)
    except Exception:
        error_detail = response.text

    logger.error(f"Availability check failed: {response.status_code} - {error_detail}")
    raise BackendAPIError(response.status_code, error_detail)