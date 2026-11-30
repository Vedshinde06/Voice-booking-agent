"""
FastAPI backend for Appointment Agent.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel

from app.agents.checkpointer import init_checkpointer, close_checkpointer
from app.agents.graph import create_booking_graph
from app.core.config import get_settings
from app.core.database import close_db, init_db
from app.routers import appointments, availability, providers, services, users, agent

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler."""
    # Startup
    await init_db()
    
    # Initialize the checkpointer and compile the graph
    checkpointer = await init_checkpointer()
    create_booking_graph(checkpointer)
    
    yield
    
    # Shutdown
    await close_checkpointer()
    await close_db()


app = FastAPI(
    title=settings.app_name,
    description="Backend API for Appointment Booking Agent",
    version=settings.app_version,
    lifespan=lifespan,
)


class HealthResponse(BaseModel):
    """Health check response model."""
    status: str
    service: str
    version: str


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
        docs_url="/docs",
    )


@app.get("/health", response_model=HealthResponse, tags=["Health"])
async def health_check() -> HealthResponse:
    """Health check endpoint - returns service status."""
    return HealthResponse(
        status="healthy",
        service="appointment-agent",
        version=settings.app_version,
    )


# Include routers
app.include_router(users)
app.include_router(providers)
app.include_router(services)
app.include_router(appointments)
app.include_router(availability)
app.include_router(agent)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=settings.host, port=settings.port)