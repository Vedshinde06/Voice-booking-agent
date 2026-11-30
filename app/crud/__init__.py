"""CRUD operations package."""
from app.crud.appointments import appointment_crud
from app.crud.providers import provider_crud
from app.crud.services import service_crud
from app.crud.users import user_crud

__all__ = [
    "appointment_crud",
    "provider_crud",
    "service_crud",
    "user_crud",
]