"""Tests for LLM fallback behavior."""
from __future__ import annotations

import logging
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from app.services.llm.client import LLMClient


def _settings(**overrides):
    class S:
        llm_provider = "nvidia"
        nvidia_api_key = "nvidia-key"
        nvidia_model = "nvidia/model"
        nvidia_temperature = 0.0
        nvidia_max_tokens = 100
        nvidia_timeout = 30
        nvidia_base_url = "https://example.com/v1"
        groq_api_key = "groq-key"
        groq_model = "groq/model"
        groq_temperature = 0.0
        groq_max_tokens = 100
        groq_timeout = 30
        llm_fallback_provider = "groq"

        def resolved_llm_fallback_provider(self):
            v = (self.llm_fallback_provider or "").strip().lower()
            if v in {"groq", "none"}:
                return v
            return "groq" if self.groq_api_key else "none"

    s = S()
    for k, v in overrides.items():
        setattr(s, k, v)
    return s


@pytest.mark.asyncio
async def test_fallback_used_on_429(monkeypatch, caplog):
    monkeypatch.setattr("app.services.llm.client.get_settings", lambda: _settings())
    client = LLMClient()

    primary = AsyncMock()
    primary.ainvoke = AsyncMock(side_effect=Exception("429 Too Many Requests"))
    primary.bind_tools = lambda tools: primary
    client._client = primary

    fallback = LLMClient(provider="groq")
    fallback_client = AsyncMock()
    fallback_client.ainvoke = AsyncMock(return_value=AIMessage(content="ok-from-fallback"))
    fallback_client.bind_tools = lambda tools: fallback_client
    fallback._client = fallback_client
    client._fallback_client = fallback

    caplog.set_level(logging.WARNING)
    result = await client.ainvoke_with_tools([HumanMessage(content="hi")], operation="test")

    assert isinstance(result, AIMessage)
    assert result.content == "ok-from-fallback"
    assert primary.ainvoke.await_count == 1
    assert fallback_client.ainvoke.await_count == 1
    assert any("LLM fallback used: nvidia->groq" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_no_fallback_on_400(monkeypatch):
    monkeypatch.setattr("app.services.llm.client.get_settings", lambda: _settings())
    client = LLMClient()

    primary = AsyncMock()
    primary.ainvoke = AsyncMock(side_effect=Exception("400 Bad Request"))
    primary.bind_tools = lambda tools: primary
    client._client = primary

    fallback = LLMClient(provider="groq")
    fallback_client = AsyncMock()
    fallback_client.ainvoke = AsyncMock(return_value=AIMessage(content="should-not-be-used"))
    fallback_client.bind_tools = lambda tools: fallback_client
    fallback._client = fallback_client
    client._fallback_client = fallback

    with pytest.raises(Exception, match="400"):
        await client.ainvoke_with_tools([HumanMessage(content="hi")], operation="test")

    assert fallback_client.ainvoke.await_count == 0


@pytest.mark.asyncio
async def test_both_fail_maps_to_503_at_route_level(monkeypatch):
    # Route mapping test: agent router converts LLM-ish failures to 503.
    from fastapi import HTTPException

    agent_router_module = __import__("app.routers.agent", fromlist=["chat_with_agent", "ChatRequest", "booking_agent"])
    req = agent_router_module.ChatRequest(message="hello", session_id="session-12345", channel="text")

    class DummyHTTPReq:
        headers = {}
        client = type("C", (), {"host": "127.0.0.1"})()

    class FakeAgent:
        async def chat(self, *args, **kwargs):
            raise Exception("429 rate limit from primary and fallback also failed")

    monkeypatch.setattr(agent_router_module, "booking_agent", FakeAgent())

    # Dev mode skips caps/limits.
    monkeypatch.setenv("ENVIRONMENT", "development")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        with pytest.raises(HTTPException) as exc:
            await agent_router_module.chat_with_agent(req, DummyHTTPReq(), db=None)  # type: ignore[arg-type]
        assert exc.value.status_code == 503
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_primary_success_no_fallback(monkeypatch):
    monkeypatch.setattr("app.services.llm.client.get_settings", lambda: _settings())
    client = LLMClient()

    primary = AsyncMock()
    primary.ainvoke = AsyncMock(return_value=AIMessage(content="primary-ok"))
    primary.bind_tools = lambda tools: primary
    client._client = primary

    fallback = LLMClient(provider="groq")
    fallback_client = AsyncMock()
    fallback_client.ainvoke = AsyncMock(return_value=AIMessage(content="fallback"))
    fallback_client.bind_tools = lambda tools: fallback_client
    fallback._client = fallback_client
    client._fallback_client = fallback

    result = await client.ainvoke([HumanMessage(content="hi")], operation="test")

    assert result == "primary-ok"
    assert primary.ainvoke.await_count == 1
    assert fallback_client.ainvoke.await_count == 0

class _StatusError(Exception):
    def __init__(self, status_code: int, message: str = "err"):
        super().__init__(message)
        self.status_code = status_code


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [410, 404, 401, 403, 429, 503])
async def test_fallback_used_on_status_codes(monkeypatch, caplog, status_code):
    monkeypatch.setattr("app.services.llm.client.get_settings", lambda: _settings())
    import app.services.llm.client as llm_client_module
    llm_client_module._logged_primary_unavailable_statuses.clear()

    client = LLMClient()
    primary = AsyncMock()
    primary.ainvoke = AsyncMock(side_effect=_StatusError(status_code, f"{status_code} error"))
    primary.bind_tools = lambda tools: primary
    client._client = primary

    fallback = LLMClient(provider="groq")
    fallback_client = AsyncMock()
    fallback_client.ainvoke = AsyncMock(return_value=AIMessage(content="ok-from-fallback"))
    fallback_client.bind_tools = lambda tools: fallback_client
    fallback._client = fallback_client
    client._fallback_client = fallback

    caplog.set_level(logging.WARNING)
    result = await client.ainvoke_with_tools([HumanMessage(content="hi")], operation="test")

    assert isinstance(result, AIMessage)
    assert result.content == "ok-from-fallback"
    assert primary.ainvoke.await_count == 1
    assert fallback_client.ainvoke.await_count == 1
    assert any("LLM fallback used: nvidia->groq" in r.message for r in caplog.records)
    if status_code in {401, 403, 404, 410}:
        assert any(
            f"Primary LLM unavailable ({status_code}): check NVIDIA_MODEL and NVIDIA_API_KEY" in r.message
            and r.levelno == logging.ERROR
            for r in caplog.records
        )
        # once per process per status code
        caplog.clear()
        primary2 = AsyncMock()
        primary2.ainvoke = AsyncMock(side_effect=_StatusError(status_code, f"{status_code} error"))
        primary2.bind_tools = lambda tools: primary2
        client._client = primary2
        fallback_client.ainvoke = AsyncMock(return_value=AIMessage(content="ok-again"))
        await client.ainvoke_with_tools([HumanMessage(content="hi2")], operation="test")
        assert not any("Primary LLM unavailable" in r.message for r in caplog.records)


@pytest.mark.asyncio
async def test_fallback_used_on_timeout(monkeypatch, caplog):
    monkeypatch.setattr("app.services.llm.client.get_settings", lambda: _settings())
    client = LLMClient()

    primary = AsyncMock()
    primary.ainvoke = AsyncMock(side_effect=TimeoutError("timed out"))
    primary.bind_tools = lambda tools: primary
    client._client = primary

    fallback = LLMClient(provider="groq")
    fallback_client = AsyncMock()
    fallback_client.ainvoke = AsyncMock(return_value=AIMessage(content="ok-from-fallback"))
    fallback_client.bind_tools = lambda tools: fallback_client
    fallback._client = fallback_client
    client._fallback_client = fallback

    caplog.set_level(logging.WARNING)
    result = await client.ainvoke_with_tools([HumanMessage(content="hi")], operation="test")
    assert result.content == "ok-from-fallback"
    assert fallback_client.ainvoke.await_count == 1


@pytest.mark.asyncio
async def test_no_fallback_on_400_status(monkeypatch):
    monkeypatch.setattr("app.services.llm.client.get_settings", lambda: _settings())
    client = LLMClient()

    primary = AsyncMock()
    primary.ainvoke = AsyncMock(side_effect=_StatusError(400, "400 Bad Request"))
    primary.bind_tools = lambda tools: primary
    client._client = primary

    fallback = LLMClient(provider="groq")
    fallback_client = AsyncMock()
    fallback_client.ainvoke = AsyncMock(return_value=AIMessage(content="should-not-be-used"))
    fallback_client.bind_tools = lambda tools: fallback_client
    fallback._client = fallback_client
    client._fallback_client = fallback

    with pytest.raises(Exception):
        await client.ainvoke_with_tools([HumanMessage(content="hi")], operation="test")

    assert fallback_client.ainvoke.await_count == 0


@pytest.mark.asyncio
async def test_both_fail_maps_to_503_for_status_410(monkeypatch):
    # Route mapping test: agent router converts LLM-ish failures to 503.
    from fastapi import HTTPException

    agent_router_module = __import__("app.routers.agent", fromlist=["chat_with_agent", "ChatRequest", "booking_agent"])
    req = agent_router_module.ChatRequest(message="hello", session_id="session-12345", channel="text")

    class DummyHTTPReq:
        headers = {}
        client = type("C", (), {"host": "127.0.0.1"})()

    class FakeAgent:
        async def chat(self, *args, **kwargs):
            raise Exception("LLM 410 gone and fallback failed")

    monkeypatch.setattr(agent_router_module, "booking_agent", FakeAgent())
    monkeypatch.setenv("ENVIRONMENT", "development")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        with pytest.raises(HTTPException) as exc:
            await agent_router_module.chat_with_agent(req, DummyHTTPReq(), db=None)  # type: ignore[arg-type]
        assert exc.value.status_code == 503
    finally:
        get_settings.cache_clear()
