"""
POST /agent/warmup: one tiny background model request at the start of a voice call.

Same internal-key auth as voice /agent/chat (production only), 202 at once,
one model call, never raises, process-wide 120 s cooldown. The model is faked:
no network, no DB.
"""
import importlib
import logging
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import HumanMessage

from app.services.llm import warmup
from app.services.llm.client import LLMClient

KEY = "test-internal-key"
WARMUP_LOGGER = "app.services.llm.warmup"


class FakeChatModel:
    """Stands in for the ChatOpenAI client: records bind() kwargs and ainvoke() calls."""

    def __init__(self, error: Exception | None = None):
        self.error = error
        self.bind_kwargs: list[dict] = []
        self.calls: list[list] = []
        self.tools_bound = False

    def bind(self, **kwargs):
        self.bind_kwargs.append(kwargs)
        return self

    def bind_tools(self, tools):
        self.tools_bound = True
        return self

    async def ainvoke(self, messages):
        self.calls.append(messages)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(content="Hello")


def _agent_router():
    """The agent router module currently loaded (other tests may reload it)."""
    return sys.modules.get("app.routers.agent") or importlib.import_module("app.routers.agent")


@pytest.fixture(autouse=True)
def _fresh_cooldown():
    warmup.reset_warmup_cooldown()
    yield
    warmup.reset_warmup_cooldown()


@asynccontextmanager
async def _client(model: FakeChatModel, environment: str = "production"):
    agent_router = _agent_router()
    app = FastAPI()
    app.include_router(agent_router.router)
    settings = SimpleNamespace(environment=environment, internal_api_key=KEY)
    with (
        patch.object(agent_router, "get_settings", return_value=settings),
        patch("app.services.llm.client.get_llm_client", return_value=SimpleNamespace(client=model)),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client


async def _post(client, key: str | None = KEY):
    headers = {"X-Internal-Key": key} if key is not None else {}
    return await client.post("/agent/warmup", headers=headers)


@pytest.mark.asyncio
@pytest.mark.parametrize("key", [None, "wrong-key"])
async def test_requires_internal_key(key):
    model = FakeChatModel()
    async with _client(model) as client:
        resp = await _post(client, key)
    assert resp.status_code == 401
    assert model.calls == []


@pytest.mark.asyncio
async def test_returns_202_and_calls_model_once(caplog):
    model = FakeChatModel()
    with caplog.at_level(logging.INFO, logger=WARMUP_LOGGER):
        async with _client(model) as client:
            resp = await _post(client)

    assert resp.status_code == 202
    assert len(model.calls) == 1
    # one-word prompt, small max_tokens, no tools
    assert [type(m) for m in model.calls[0]] == [HumanMessage]
    assert len(model.calls[0][0].content.split()) == 1
    assert model.bind_kwargs == [{"max_tokens": warmup.WARMUP_MAX_TOKENS}]
    assert warmup.WARMUP_MAX_TOKENS <= 8
    assert model.tools_bound is False
    lines = [r.getMessage() for r in caplog.records if r.name == WARMUP_LOGGER]
    assert len(lines) == 1 and lines[0].startswith("warmup: ok latency_ms=")
    assert lines[0].split("=")[1].isdigit()


@pytest.mark.asyncio
async def test_model_error_is_swallowed(caplog):
    model = FakeChatModel(error=RuntimeError("upstream 500 with SECRET-BODY"))
    with caplog.at_level(logging.INFO, logger=WARMUP_LOGGER):
        async with _client(model) as client:
            resp = await _post(client)

    assert resp.status_code == 202
    assert len(model.calls) == 1
    lines = [r.getMessage() for r in caplog.records if r.name == WARMUP_LOGGER]
    assert lines == ["warmup: failed"]
    assert "SECRET-BODY" not in caplog.text


@pytest.mark.asyncio
async def test_client_construction_error_is_swallowed(caplog):
    """get_llm_client() itself failing (e.g. missing key) is also only 'warmup: failed'."""
    agent_router = _agent_router()
    app = FastAPI()
    app.include_router(agent_router.router)
    settings = SimpleNamespace(environment="production", internal_api_key=KEY)
    with (
        patch.object(agent_router, "get_settings", return_value=settings),
        patch("app.services.llm.client.get_llm_client", side_effect=ValueError("NVIDIA_API_KEY")),
        caplog.at_level(logging.INFO, logger=WARMUP_LOGGER),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await _post(client)
    assert resp.status_code == 202
    assert [r.getMessage() for r in caplog.records if r.name == WARMUP_LOGGER] == ["warmup: failed"]


@pytest.mark.asyncio
async def test_second_call_inside_cooldown_is_skipped(caplog):
    model = FakeChatModel()
    with caplog.at_level(logging.INFO, logger=WARMUP_LOGGER):
        async with _client(model) as client:
            first = await _post(client)
            second = await _post(client)

    assert first.status_code == 202 and second.status_code == 202
    assert len(model.calls) == 1
    lines = [r.getMessage() for r in caplog.records if r.name == WARMUP_LOGGER]
    assert "warmup: skipped, cooldown" in lines


def test_cooldown_window_is_120_seconds():
    assert warmup.WARMUP_COOLDOWN_SECONDS == 120.0
    assert warmup.claim_warmup_slot(now=1000.0) is True
    assert warmup.claim_warmup_slot(now=1000.0 + 119.9) is False
    assert warmup.claim_warmup_slot(now=1000.0 + 120.0) is True


@pytest.mark.asyncio
async def test_rejected_call_does_not_start_the_cooldown():
    model = FakeChatModel()
    async with _client(model) as client:
        assert (await _post(client, None)).status_code == 401
        assert (await _post(client)).status_code == 202
    assert len(model.calls) == 1


@pytest.mark.asyncio
async def test_development_needs_no_key_like_chat():
    model = FakeChatModel()
    async with _client(model, environment="development") as client:
        resp = await _post(client, None)
    assert resp.status_code == 202
    assert len(model.calls) == 1


def test_warmup_uses_the_chat_client_with_thinking_off():
    """The chat model client carries Nemotron's thinking-off body; bind() keeps it."""
    llm = LLMClient(
        api_key="test-key-not-real",
        model="nvidia/nemotron-test",
        provider="nvidia",
        base_url="http://127.0.0.1:9",
    )
    bound = llm.client.bind(max_tokens=warmup.WARMUP_MAX_TOKENS)
    assert llm.client.extra_body == {"chat_template_kwargs": {"enable_thinking": False}}
    assert bound.bound is llm.client
    assert bound.kwargs == {"max_tokens": warmup.WARMUP_MAX_TOKENS}
