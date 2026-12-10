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
    cp._checkpointer_cm = None
    cp._checkpointer_type = "unknown"
    yield
    await cp.close_checkpointer()
    cp._checkpointer = None
    cp._checkpointer_cm = None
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
