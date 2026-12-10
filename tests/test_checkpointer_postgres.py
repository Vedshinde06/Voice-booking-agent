"""Tests for Postgres checkpointer persistence and startup behavior."""
from __future__ import annotations

import asyncio
import os
import sys
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage, HumanMessage

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

# psycopg async checkpointer on Windows needs Selector event loop.
if sys.platform == "win32":
    try:
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    except Exception:
        pass


@pytest_asyncio.fixture
async def postgres_checkpointer_env(monkeypatch, test_database_url):
    """Configure env for real Postgres checkpointer against the test DB."""
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    monkeypatch.setenv("USE_MEMORY_CHECKPOINTER", "0")
    monkeypatch.setenv("ENVIRONMENT", "development")

    from app.core.config import get_settings

    get_settings.cache_clear()

    # reset checkpointer globals
    import app.agents.checkpointer as cp

    await cp.close_checkpointer()
    cp._checkpointer = None
    cp._checkpointer_pool = None
    cp._checkpointer_type = "unknown"
    yield
    await cp.close_checkpointer()
    cp._checkpointer = None
    cp._checkpointer_pool = None
    cp._checkpointer_type = "unknown"
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_checkpointer_persists_across_rebuild(postgres_checkpointer_env, test_database_url):
    """Real Postgres checkpointer: state persists across graph rebuild for same session."""
    import app.agents.checkpointer as cp
    from app.agents.graph import create_booking_graph

    # init real postgres checkpointer
    checkpointer = await cp.init_checkpointer()
    assert cp.get_checkpointer_status() == "postgres", "test requires real Postgres checkpointer (not memory)"

    # Build graph with mocked LLM client that returns a plain reply
    with patch("app.services.llm.client.get_llm_client") as get_client:
        mock_client = AsyncMock()
        mock_client.ainvoke_with_tools = AsyncMock(return_value=AIMessage(content="Hello! How can I help?"))
        get_client.return_value = mock_client

        graph = create_booking_graph(checkpointer)
        config = {"configurable": {"thread_id": "persist-session-1"}}
        state1 = {"messages": [HumanMessage(content="hi")], "session_id": "persist-session-1", "channel": "text", "turn_count": 0}
        out1 = await graph.ainvoke(state1, config=config)
        assert out1["messages"][-1].content == "Hello! How can I help?"

        # Second turn on same graph/session
        out2 = await graph.ainvoke({"messages": [HumanMessage(content="second")]}, config=config)
        # should contain messages from first turn too
        contents = [getattr(m, "content", "") for m in out2["messages"]]
        assert "hi" in contents
        assert "second" in contents

    # Rebuild graph (simulates restart) using same Postgres checkpointer
    await cp.close_checkpointer()
    # Re-init checkpointer and graph
    checkpointer2 = await cp.init_checkpointer()
    assert cp.get_checkpointer_status() == "postgres"

    with patch("app.services.llm.client.get_llm_client") as get_client:
        mock_client = AsyncMock()
        mock_client.ainvoke_with_tools = AsyncMock(return_value=AIMessage(content="Welcome back"))
        get_client.return_value = mock_client

        graph2 = create_booking_graph(checkpointer2)
        config = {"configurable": {"thread_id": "persist-session-1"}}
        out3 = await graph2.ainvoke({"messages": [HumanMessage(content="third")]}, config=config)
        contents = [getattr(m, "content", "") for m in out3["messages"]]
        # Earlier state is still there
        assert "hi" in contents
        assert "second" in contents
        assert "third" in contents

    # Also confirm /health/ready reports postgres checkpointer
    # Build a minimal app and call readiness directly
    import app.main as main_module
    import importlib

    # ensure settings point to same DB
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    monkeypatch.setenv("USE_MEMORY_CHECKPOINTER", "0")
    monkeypatch.setenv("ENVIRONMENT", "development")
    from app.core.config import get_settings

    get_settings.cache_clear()
    importlib.reload(main_module)
    # seed a provider so readiness can be 200
    from app.core.database import async_session_maker, init_db
    from app.models.provider import Provider
    await init_db()
    async with async_session_maker() as session:
        session.add(Provider(id=1, name="Dr. P", specialization="Physio", email="p@example.com", is_active=True))
        await session.commit()

    async with AsyncClient(transport=ASGITransport(app=main_module.app), base_url="http://test") as client:
        resp = await client.get("/health/ready")
    assert resp.status_code == 200
    assert resp.json()["checkpointer"] == "postgres"
    monkeypatch.undo()


@pytest.mark.asyncio
async def test_production_startup_fails_when_postgres_checkpointer_unavailable(monkeypatch, test_database_url):
    """Production must fail startup if Postgres checkpointer cannot start (no memory fallback)."""
    import app.agents.checkpointer as cp
    from app.core.config import get_settings

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("USE_MEMORY_CHECKPOINTER", "0")
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    monkeypatch.setenv("INTERNAL_API_KEY", "k")
    monkeypatch.setenv("SECRET_KEY", "s")
    monkeypatch.setenv("CORS_ORIGINS", "https://example.com")
    get_settings.cache_clear()

    await cp.close_checkpointer()

    with patch("app.agents.checkpointer.POSTGRES_AVAILABLE", False):
        with pytest.raises(RuntimeError) as exc:
            await cp.init_checkpointer()
    assert "PostgreSQL checkpointer" in str(exc.value)
    assert cp.get_checkpointer_status() != "memory"

    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_development_falls_back_to_memory_when_postgres_unavailable(monkeypatch, test_database_url, caplog):
    """Development may fall back to memory when Postgres checkpointer can't start."""
    import app.agents.checkpointer as cp
    from app.core.config import get_settings

    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("USE_MEMORY_CHECKPOINTER", "0")
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    get_settings.cache_clear()

    await cp.close_checkpointer()
    caplog.set_level("ERROR")

    with patch("app.agents.checkpointer.POSTGRES_AVAILABLE", False):
        saver = await cp.init_checkpointer()

    assert saver is not None
    assert cp.get_checkpointer_status() == "memory"
    assert any("Falling back to in-memory checkpointer" in r.message for r in caplog.records)

    await cp.close_checkpointer()
    get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Connection-pool checkpointer: survives connections killed by the server
# ---------------------------------------------------------------------------

def _sync_dsn(test_database_url: str) -> str:
    return test_database_url.replace("postgresql+asyncpg://", "postgresql://")


async def _terminate_other_backends(test_database_url: str) -> int:
    """Kill every other session on the test database (simulates Neon closing idle connections)."""
    import psycopg

    async with await psycopg.AsyncConnection.connect(_sync_dsn(test_database_url), autocommit=True) as conn:
        cur = await conn.execute(
            "SELECT count(*) FROM ("
            " SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
            " WHERE datname = current_database() AND pid <> pg_backend_pid()"
            ") t"
        )
        row = await cur.fetchone()
        return int(row[0])


@pytest.mark.asyncio
async def test_pool_checkpointer_survives_killed_connections(postgres_checkpointer_env, test_database_url, caplog):
    """After the server kills the pool's connections, the next turn on the same session works
    and keeps the earlier state (turn_count continues)."""
    import app.agents.checkpointer as cp
    from app.agents.booking_agent import booking_agent
    from app.agents.graph import create_booking_graph

    checkpointer = await cp.init_checkpointer()
    assert cp.get_checkpointer_status() == "postgres"
    assert cp._checkpointer_pool is not None
    create_booking_graph(checkpointer)

    import uuid

    session_id = f"pool-kill-{uuid.uuid4().hex}"
    config = {"configurable": {"thread_id": session_id}}

    await booking_agent.chat("hi", session_id=session_id)
    state1 = await booking_agent.graph.aget_state(config)
    assert state1.values["turn_count"] == 1

    killed = await _terminate_other_backends(test_database_url)
    assert killed >= 1, "expected at least the pool's connection to be terminated"

    caplog.set_level("WARNING")
    await booking_agent.chat("second", session_id=session_id)
    assert not any("Failed to get state" in r.getMessage() for r in caplog.records)

    state2 = await booking_agent.graph.aget_state(config)
    assert state2.values["turn_count"] == 2
    contents = [getattr(m, "content", "") for m in state2.values["messages"]]
    assert "hi" in contents and "second" in contents


async def _seed_provider_and_reload_main(monkeypatch, test_database_url):
    import importlib

    import app.core.database as db_module
    import app.main as main_module
    from app.core.config import get_settings

    monkeypatch.setenv("DATABASE_URL", test_database_url)
    get_settings.cache_clear()
    # Fresh SQLAlchemy engine bound to this test's event loop.
    importlib.reload(db_module)
    importlib.reload(main_module)

    from app.core.database import async_session_maker, init_db
    from app.models.provider import Provider

    await init_db()
    async with async_session_maker() as session:
        session.add(Provider(id=1, name="Dr. P", specialization="Physio", email="p@example.com", is_active=True))
        await session.commit()
    return main_module


@pytest.mark.asyncio
async def test_health_ready_probes_postgres_checkpointer(postgres_checkpointer_env, test_database_url, monkeypatch):
    """/health/ready reads from the checkpointer: 200 when healthy, 503 'error' (no error text) when not."""
    import app.agents.checkpointer as cp

    await cp.init_checkpointer()
    assert cp.get_checkpointer_status() == "postgres"
    main_module = await _seed_provider_and_reload_main(monkeypatch, test_database_url)

    async with AsyncClient(transport=ASGITransport(app=main_module.app), base_url="http://test") as client:
        ok = await client.get("/health/ready")
        assert ok.status_code == 200
        assert ok.json()["checkpointer"] == "postgres"

        secret_text = "boom at db.secret-host.example:5432 password=hunter2"
        with patch.object(cp._checkpointer, "aget_tuple", AsyncMock(side_effect=RuntimeError(secret_text))):
            bad = await client.get("/health/ready")

    assert bad.status_code == 503
    body = bad.json()
    assert body["checkpointer"] == "error"
    assert body["status"] == "not_ready"
    assert set(body) == {"status", "database", "doctors", "checkpointer"}
    assert body["database"] == "ok" and body["doctors"] == 1
    for fragment in ("boom", "secret-host", "hunter2", "5432", "RuntimeError"):
        assert fragment not in bad.text


@pytest.mark.asyncio
async def test_health_ready_checkpointer_probe_times_out(postgres_checkpointer_env, test_database_url, monkeypatch):
    """A hanging checkpointer read is cut off by the timeout and reported as 503 'error'."""
    import app.agents.checkpointer as cp

    await cp.init_checkpointer()
    main_module = await _seed_provider_and_reload_main(monkeypatch, test_database_url)

    async def hang(*args, **kwargs):
        await asyncio.sleep(60)

    real_probe = cp.probe_checkpointer

    async def fast_probe(timeout_seconds: float = 3.0) -> bool:
        return await real_probe(timeout_seconds=0.2)

    with patch.object(cp._checkpointer, "aget_tuple", hang), patch.object(main_module, "probe_checkpointer", fast_probe):
        async with AsyncClient(transport=ASGITransport(app=main_module.app), base_url="http://test") as client:
            resp = await client.get("/health/ready")

    assert resp.status_code == 503
    assert resp.json()["checkpointer"] == "error"


_BAD_HOST_URL = "postgresql+asyncpg://postgres:postgres@nonexistent-host.invalid:5432/appointment_agent_test"


@pytest.mark.asyncio
async def test_production_startup_fails_when_pool_cannot_open(monkeypatch):
    """Production: pool cannot open (bad host) -> startup stops with a clear message, no memory fallback."""
    import app.agents.checkpointer as cp
    from app.core.config import get_settings

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("USE_MEMORY_CHECKPOINTER", "0")
    monkeypatch.setenv("DATABASE_URL", _BAD_HOST_URL)
    monkeypatch.setenv("INTERNAL_API_KEY", "k")
    monkeypatch.setenv("SECRET_KEY", "s")
    monkeypatch.setenv("CORS_ORIGINS", "https://example.com")
    monkeypatch.setattr(cp, "POOL_OPEN_TIMEOUT_SECONDS", 2.0)
    get_settings.cache_clear()
    await cp.close_checkpointer()

    try:
        with pytest.raises(RuntimeError) as exc:
            await cp.init_checkpointer()
        assert "Failed to initialize PostgreSQL checkpointer" in str(exc.value)
        assert "postgres:postgres@" not in str(exc.value)  # password redacted
        assert cp.get_checkpointer_status() != "memory"
        assert cp._checkpointer_pool is None
    finally:
        await cp.close_checkpointer()
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_development_falls_back_to_memory_when_pool_cannot_open(monkeypatch, caplog):
    """Development keeps its behavior: pool cannot open -> in-memory checkpointer."""
    import app.agents.checkpointer as cp
    from app.core.config import get_settings

    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("USE_MEMORY_CHECKPOINTER", "0")
    monkeypatch.setenv("DATABASE_URL", _BAD_HOST_URL)
    monkeypatch.setattr(cp, "POOL_OPEN_TIMEOUT_SECONDS", 2.0)
    get_settings.cache_clear()
    await cp.close_checkpointer()
    caplog.set_level("ERROR")

    try:
        saver = await cp.init_checkpointer()
        assert saver is not None
        assert cp.get_checkpointer_status() == "memory"
        assert cp._checkpointer_pool is None
        assert any("Falling back to in-memory checkpointer" in r.getMessage() for r in caplog.records)
    finally:
        await cp.close_checkpointer()
        get_settings.cache_clear()


def test_checkpointer_url_adds_keepalives_for_remote_hosts_only():
    from app.agents.checkpointer import get_checkpointer_database_url

    remote = get_checkpointer_database_url("postgresql+asyncpg://u:p@ep-x.neon.tech/db")
    for part in ("sslmode=require", "keepalives=1", "keepalives_idle=30", "keepalives_interval=10", "keepalives_count=3"):
        assert part in remote

    local = get_checkpointer_database_url("postgresql+asyncpg://u:p@localhost:5432/db_test")
    assert "keepalives" not in local and "sslmode" not in local
