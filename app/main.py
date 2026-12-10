"""
FastAPI backend for Appointment Agent.
"""
from contextlib import asynccontextmanager
import os
import sys
import secrets

from dotenv import load_dotenv
load_dotenv()  # Load .env into os.environ for modules that use os.getenv()

from fastapi import FastAPI, Depends, HTTPException, status, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from sqlalchemy import func, select

from app.agents.checkpointer import (
    close_checkpointer,
    get_checkpointer_status,
    init_checkpointer,
    probe_checkpointer,
)
from app.agents.graph import create_booking_graph
from app.core.config import get_settings
from app.core.database import async_session_maker, check_database_connection, close_db, init_db
from app.models.provider import Provider
from app.observability.logging_config import get_logger
from app.routers import (
    agent,
    appointments,
    availability,
    patient,
    providers,
    services,
    users,
    voice_token,
)
from app.services.doctor_cache import get_doctors

settings = get_settings()
logger = get_logger(__name__)


def get_actual_port() -> int:
    """Get the actual port from command line args or environment."""
    # Check for --port in command line args
    for i, arg in enumerate(sys.argv):
        if arg == "--port" and i + 1 < len(sys.argv):
            try:
                return int(sys.argv[i + 1])
            except ValueError:
                pass
        elif arg.startswith("--port="):
            try:
                return int(arg.split("=")[1])
            except ValueError:
                pass
    # Check PORT environment variable (common in containerized deployments)
    port_env = os.environ.get("PORT")
    if port_env:
        try:
            return int(port_env)
        except ValueError:
            pass
    # Fall back to settings
    return settings.port


def verify_internal_key(request: Request) -> None:
    """Dependency to verify X-Internal-Key header in production."""
    if not settings.is_production():
        return  # No key required in development

    provided = request.headers.get("X-Internal-Key")
    expected = settings.internal_api_key
    if not provided or not secrets.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing internal API key",
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    # Startup validation for production
    if settings.is_production():
        if not settings.internal_api_key:
            raise RuntimeError(
                "INTERNAL_API_KEY must be set in production. "
                "Generate with: openssl rand -hex 32"
            )
        if not settings.secret_key:
            raise RuntimeError(
                "SECRET_KEY must be set in production. "
                "Generate with: openssl rand -hex 32"
            )
        cors_origins = settings.get_cors_origins()
        if "*" in cors_origins:
            raise RuntimeError(
                "CORS_ORIGINS cannot contain '*' in production. "
                "Specify explicit origins (e.g., https://app.example.com)."
            )

    # Startup
    await init_db()

    # Warm the doctor cache once. Best effort: a failure must not block startup.
    try:
        await get_doctors()
    except Exception as e:
        logger.error(
            "Failed to warm doctor cache at startup: %s: %s",
            type(e).__name__,
            e,
        )

    # Set the base URL for agent tools to call the backend
    # Use 127.0.0.1 instead of 0.0.0.0 for internal connections
    host = "127.0.0.1" if settings.host == "0.0.0.0" else settings.host
    port = get_actual_port()
    os.environ["BACKEND_BASE_URL"] = f"http://{host}:{port}"

    # Initialize the checkpointer and compile the graph
    checkpointer = await init_checkpointer()
    create_booking_graph(checkpointer)

    yield

    # Shutdown
    await close_checkpointer()
    await close_db()


# Configure docs URLs based on environment
docs_url = None if settings.is_production() else "/docs"
redoc_url = None if settings.is_production() else "/redoc"
openapi_url = None if settings.is_production() else "/openapi.json"

app = FastAPI(
    title=settings.app_name,
    description="Backend API for Appointment Booking Agent",
    version=settings.app_version,
    lifespan=lifespan,
    docs_url=docs_url,
    redoc_url=redoc_url,
    openapi_url=openapi_url,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"],
)


class HealthResponse(BaseModel):
    """Health check response model."""
    status: str
    service: str
    version: str


class ReadinessResponse(BaseModel):
    """Readiness check response model (no sensitive details)."""
    status: str
    database: str
    doctors: int
    checkpointer: str


class RootResponse(BaseModel):
    """Root endpoint response model."""
    message: str
    service: str
    docs_url: str


@app.get("/", response_model=RootResponse, tags=["Root"])
async def root() -> RootResponse:
    """Root endpoint - returns basic service info."""
    return RootResponse(
        message="Welcome to Appointment Agent API",
        service="appointment-agent",
        docs_url="/docs" if not settings.is_production() else "disabled in production",
    )


@app.get("/health", response_model=HealthResponse, tags=["Health"])
async def health_check() -> HealthResponse:
    """Health check endpoint - returns service status."""
    return HealthResponse(
        status="healthy",
        service="appointment-agent",
        version=settings.app_version,
    )


@app.get(
    "/health/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse}},
    tags=["Health"],
)
async def readiness_check() -> JSONResponse:
    """Readiness check: verifies DB connectivity and minimum seeded data.

    Public, no secrets, no internal error text/hostnames.
    """
    db_ok = await check_database_connection(timeout_seconds=3.0)
    doctors_count = 0
    if db_ok:
        try:
            async with async_session_maker() as session:
                result = await session.execute(select(func.count()).select_from(Provider))
                doctors_count = int(result.scalar_one() or 0)
        except Exception as exc:
            # Do not leak DB error details; report as not ready.
            logger.warning("Readiness provider count failed: %s", type(exc).__name__)
            db_ok = False
            doctors_count = 0

    # Probe the checkpointer with a real read (its own connection pool, separate from
    # the SQLAlchemy engine). Skipped only when no checkpointer was initialized.
    checkpointer_status = get_checkpointer_status()
    checkpointer_ok = True
    if checkpointer_status in {"memory", "postgres"}:
        checkpointer_ok = await probe_checkpointer(timeout_seconds=3.0)
        if not checkpointer_ok:
            checkpointer_status = "error"

    body = ReadinessResponse(
        status="ready" if (db_ok and doctors_count >= 1 and checkpointer_ok) else "not_ready",
        database="ok" if db_ok else "error",
        doctors=doctors_count,
        checkpointer=checkpointer_status,
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if body.status == "ready" else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=body.model_dump(),
    )


# Include routers with internal key protection for CRUD in production
# Public endpoints (no key): GET /health, POST /agent/chat, POST /api/session-token, /patient/auth/*
app.include_router(agent)
app.include_router(voice_token)
app.include_router(patient)

# CRUD routers - require X-Internal-Key in production
app.include_router(users, dependencies=[Depends(verify_internal_key)])
app.include_router(providers, dependencies=[Depends(verify_internal_key)])
app.include_router(services, dependencies=[Depends(verify_internal_key)])
app.include_router(appointments, dependencies=[Depends(verify_internal_key)])
app.include_router(availability, dependencies=[Depends(verify_internal_key)])


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.host, port=settings.port)