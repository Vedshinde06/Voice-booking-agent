"""
Pytest fixtures for testing.

Provides:
- test database setup (PostgreSQL test database)
- settings override fixture
- FastAPI app with test DB
- async client for testing
"""
import asyncio
import os
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, patch

# =====================================================================
# CRITICAL: Set test DATABASE_URL at the VERY TOP, before ANY app imports
# =====================================================================
def _get_test_database_url() -> str:
    """Get the test database URL from environment or derive it."""
    test_url = os.environ.get("TEST_DATABASE_URL")
    if test_url:
        return test_url
    
    # Derive from DATABASE_URL
    db_url = os.environ.get("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_agent")
    if db_url.endswith("/appointment_agent"):
        test_url = db_url.replace("/appointment_agent", "/appointment_agent_test")
    elif "_test" not in db_url:
        test_url = db_url + "_test"
    else:
        test_url = db_url
    
    return test_url

# Set the test database URL in the environment BEFORE any app imports
# This ensures the app's engine (created at import time) uses the test DB
TEST_DATABASE_URL = _get_test_database_url()
os.environ["DATABASE_URL"] = TEST_DATABASE_URL

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


# =====================================================================
# Test Database Setup
# =====================================================================

def get_test_database_url() -> str:
    """Get the test database URL from environment."""
    return os.environ.get("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_agent_test")


def get_dev_database_url() -> str:
    """Get the development database URL."""
    return "postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_agent"


@pytest.fixture(scope="session")
def test_database_url() -> str:
    """Get the test database URL, ensuring it's not the dev database."""
    test_url = get_test_database_url()
    dev_url = get_dev_database_url()
    
    if test_url == dev_url:
        from app.core.database import redact_database_url

        pytest.fail(
            f"TEST_DATABASE_URL ({redact_database_url(test_url)}) equals the dev "
            f"database ({redact_database_url(dev_url)}). "
            "Refusing to run tests against the development database. "
            "Set TEST_DATABASE_URL to a different database."
        )
    return test_url


# Sync engine for table creation (session-scoped)
@pytest.fixture(scope="session")
def sync_engine(test_database_url: str):
    """Create synchronous test database engine for table creation."""
    sync_url = test_database_url.replace("postgresql+asyncpg://", "postgresql://")
    # Ensure the database exists (create if not exists)
    _ensure_database_exists(sync_url)
    from sqlalchemy.pool import NullPool
    engine = create_engine(sync_url, echo=False, pool_pre_ping=True, poolclass=NullPool)
    yield engine
    engine.dispose()


def _ensure_database_exists(sync_url: str) -> None:
    """Create the test database if it doesn't exist."""
    from sqlalchemy import create_engine, text
    # Connect to postgres database to create the test database
    if sync_url.endswith("/appointment_agent_test"):
        admin_url = sync_url.replace("/appointment_agent_test", "/postgres")
    else:
        admin_url = sync_url.rsplit("/", 1)[0] + "/postgres"
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    db_name = sync_url.rsplit("/", 1)[-1]
    with admin_engine.connect() as conn:
        result = conn.execute(text(f"SELECT 1 FROM pg_database WHERE datname = '{db_name}'"))
        if not result.scalar():
            conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    admin_engine.dispose()


# Guard: verify the app's actual engine URL uses the test database
@pytest.fixture(scope="session", autouse=True)
def guard_app_engine_url():
    """Verify the app's engine URL points to the test database."""
    # This runs after the app's engine is created (which happens at import time)
    # We need to import the engine to check it
    from app.core.database import engine as app_engine, redact_database_url
    url_str = str(app_engine.url)
    
    # Guard a: database name must end with "_test" (strip query parameters)
    db_name = url_str.rsplit("/", 1)[-1].split("?")[0]
    if not db_name.endswith("_test"):
        pytest.fail(
            f"Guard failed: app engine database name '{db_name}' does not end with '_test'. "
            f"URL: {redact_database_url(url_str)}. Tests must run against a test database."
        )
    
    # Guard b: host must be localhost, 127.0.0.1, or docker-compose service name
    # Extract host from URL
    host_part = url_str.split("@")[-1].split("/")[0]
    host = host_part.split(":")[0]
    allowed_hosts = {"localhost", "127.0.0.1", "postgres", "db", "database"}
    if host not in allowed_hosts:
        pytest.fail(
            f"Guard failed: app engine host '{host}' is not allowed. "
            f"Allowed: {allowed_hosts}. URL: {redact_database_url(url_str)}. "
            "Tests must not run against remote databases (e.g., Neon)."
        )


# Create tables once per session (sync fixture)
@pytest.fixture(scope="session", autouse=True)
def create_test_tables(sync_engine):
    """Create all tables in the test database once per session."""
    from app.core.base import Base
    # Import all models so they're registered in Base.metadata
    from app.models import (  # noqa: F401
        appointment,
        otp,
        patient_session,
        provider,
        service,
        user,
        usage,
    )
    Base.metadata.create_all(sync_engine)
    yield
    Base.metadata.drop_all(sync_engine)


# Truncate tables before each test (function-scoped, autouse) - use SYNC engine for reliable TRUNCATE
# This runs FIRST, before any async engine is created
@pytest.fixture(autouse=True)
def clean_tables(request, sync_engine):
    """Clean all tables between tests using sync engine for guaranteed visibility."""
    from app.core.base import Base
    from app.models import (  # noqa: F401
        appointment,
        otp,
        patient_session,
        provider,
        service,
        user,
        usage,
    )
    from sqlalchemy import text
    
    # Get all table names in reverse order for foreign key constraints
    table_names = [table.name for table in Base.metadata.sorted_tables]
    print(f"\n[CLEAN] Tables to clean: {table_names}", flush=True)
    
    def do_clean():
        with sync_engine.begin() as conn:
            for table_name in reversed(table_names):
                conn.execute(text(f'TRUNCATE TABLE "{table_name}" RESTART IDENTITY CASCADE'))
    
    # Print for debugging
    print(f"\n[CLEAN] Before test: {request.node.name}", flush=True)
    do_clean()
    
    # Verify clean worked with sync engine
    with sync_engine.begin() as conn:
        for table_name in table_names:
            result = conn.execute(text(f'SELECT COUNT(*) FROM "{table_name}"'))
            count = result.scalar()
            print(f"[CLEAN VERIFY] Table {table_name}: {count} rows", flush=True)
    
    yield
    
    # Also clean after test (in case test didn't commit)
    do_clean()
    print(f"[CLEAN] After test: {request.node.name}", flush=True)


# Async engine for tests (function-scoped) - created AFTER clean_tables runs
@pytest_asyncio.fixture(scope="function")
async def test_engine(test_database_url: str, clean_tables):
    """Create test database engine with connection pooling disabled for test isolation.
    
    Depends on clean_tables to ensure tables are clean before engine creation.
    """
    from sqlalchemy.pool import NullPool
    
    # Disable connection pooling to ensure each connection sees latest committed state
    # Disable prepared statement cache to prevent stale query plans
    # Disable SSL for local test database
    engine = create_async_engine(
        test_database_url, 
        echo=False, 
        pool_pre_ping=True,
        poolclass=NullPool,  # No connection pooling - fresh connection each time
        connect_args={
            "prepared_statement_cache_size": 0,
            "ssl": False,
            "gsslib": "sspi",
        },
    )
    
    yield engine
    await engine.dispose()


# Session maker for tests (function-scoped)
@pytest_asyncio.fixture(scope="function")
async def test_session_maker(test_engine):
    """Create test session factory."""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    
    return async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)


# =====================================================================
# Settings Override Fixture
# =====================================================================

class SettingsOverride:
    """Context manager to temporarily override settings."""
    
    def __init__(self, **overrides):
        self.overrides = overrides
        self.original_values = {}
    
    def __enter__(self):
        from app.core.config import get_settings
        settings = get_settings()
        
        # Store original values
        for key in self.overrides:
            if hasattr(settings, key):
                self.original_values[key] = getattr(settings, key)
            # Set new value
            setattr(settings, key, self.overrides[key])
        
        # Clear cache so new settings are picked up
        get_settings.cache_clear()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        from app.core.config import get_settings
        settings = get_settings()
        
        # Restore original values
        for key, value in self.original_values.items():
            setattr(settings, key, value)
        
        get_settings.cache_clear()


@pytest.fixture
def settings_override():
    """Fixture to temporarily override settings.
    
    Usage:
        def test_something(settings_override):
            with settings_override(daily_chat_turn_cap=5, environment="production"):
                # test with overridden settings
                pass
    """
    return SettingsOverride


# =====================================================================
# Test App Factory (creates fresh app per test)
# =====================================================================

async def create_test_app(test_session_maker, **settings_overrides):
    """Create a fresh FastAPI app configured for testing with the test database."""
    from app.core.config import get_settings
    from app.core.config import Settings
    
    # Apply settings overrides
    settings = get_settings()
    original_values = {}
    for key, value in settings_overrides.items():
        if hasattr(settings, key):
            original_values[key] = getattr(settings, key)
        setattr(settings, key, value)
    get_settings.cache_clear()
    
    # Reload modules to pick up new settings
    import importlib
    import app.core.config as config_module
    importlib.reload(config_module)
    
    import app.core.database as db_module
    importlib.reload(db_module)
    
    import app.core.rate_limiter as rl_module
    importlib.reload(rl_module)
    
    import app.main as main_module
    importlib.reload(main_module)
    from app.main import app
    
    # Override the database dependency to use test session maker
    from app.core.database import get_db
    
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with test_session_maker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()
    
    app.dependency_overrides[get_db] = override_get_db
    
    # Disable lifespan
    @asynccontextmanager
    async def noop_lifespan(app):
        yield
    app.router.lifespan_context = noop_lifespan
    
    # Store original values for cleanup
    app._test_settings_original = original_values
    
    return app


@pytest_asyncio.fixture
async def async_client(test_session_maker) -> AsyncGenerator[AsyncClient, None]:
    """Create an async HTTP client for testing with a fresh app."""
    # Default to production settings
    app = await create_test_app(
        test_session_maker,
        environment="production",
        database_url=get_test_database_url(),
        internal_api_key="test-secret-key",
        nvidia_api_key="fake-key-for-testing",
        groq_api_key="fake-key-for-testing",
        use_memory_checkpointer="1",
    )
    
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Attach app and session_maker to client for test access
        client._test_app = app
        client._test_session_maker = test_session_maker
        yield client
    
    # Cleanup
    app.dependency_overrides.clear()
    # Restore settings
    from app.core.config import get_settings
    settings = get_settings()
    for key, value in app._test_settings_original.items():
        setattr(settings, key, value)
    get_settings.cache_clear()


# =====================================================================
# Mock LLM Client Fixture
# =====================================================================

@pytest.fixture(autouse=True)
def mock_llm_client():
    """Mock the LLM client to avoid real API calls."""
    from langchain_core.messages import AIMessage
    
    mock_client = AsyncMock()
    mock_client.ainvoke_with_tools = AsyncMock(return_value=AIMessage(content="OK", tool_calls=[]))
    mock_client.ainvoke = AsyncMock(return_value=AIMessage(content="OK"))
    
    with patch("app.services.llm.client.get_llm_client", return_value=mock_client):
        yield mock_client


# =====================================================================
# Rate Limiter Reset Fixture
# =====================================================================

@pytest.fixture(autouse=True)
def reset_rate_limiter():
    """Reset the global rate limiter between tests."""
    import app.core.rate_limiter as rl_module
    rl_module._limiter = None
    yield
    rl_module._limiter = None


@pytest.fixture(autouse=True)
def reset_doctor_cache():
    """Reset the singleton doctor cache before and after each test."""
    import asyncio

    from app.services.doctor_cache import DoctorCache

    DoctorCache._instance = None
    DoctorCache._lock = asyncio.Lock()
    yield
    DoctorCache._instance = None
    DoctorCache._lock = asyncio.Lock()