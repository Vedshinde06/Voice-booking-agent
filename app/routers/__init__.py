"""API routers package."""
from app.routers.availability import router as availability_router
from app.routers.appointments import router as appointments_router
from app.routers.agent import router as agent_router
from app.routers.patient import router as patient_router
from app.routers.providers import router as providers_router
from app.routers.services import router as services_router
from app.routers.users import router as users_router
from app.routers.voice_token import router as voice_token_router

# Export as module attributes for easy importing
users = users_router
providers = providers_router
services = services_router
appointments = appointments_router
availability = availability_router
agent = agent_router
voice_token = voice_token_router
patient = patient_router

__all__ = [
    "appointments",
    "availability",
    "agent",
    "patient",
    "providers",
    "services",
    "users",
    "voice_token",
]
