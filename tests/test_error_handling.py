"""
Unit tests for error handling in the booking agent.

Tests cover:
1. 429 rate limit with retry_after <= 20s: wait once and retry successfully
2. 429 rate limit with retry_after > 20s: raise for HTTP 503 with detail
3. 400/history problems: log details and retry or 503
4. Tool call cap: log tool names, return "Sorry..." (only allowed case)
5. Post-booking scenario: failed turn doesn't break subsequent turns
6. Router error handling: 429 -> 503 mapping
"""
import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command
from langgraph.graph import END
from groq import RateLimitError
from httpx import ASGITransport, AsyncClient

import sys
sys.path.insert(0, ".")

from app.services.llm.client import LLMClient, parse_retry_after, MAX_AUTO_RETRY_WAIT
from app.agents.graph import _build_messages, chat_node, MAX_TOOL_CALLS_PER_TURN
from app.agents.state import BookingConversationState
from app.agents.booking_agent import booking_agent


# =====================================================================
# Test 1: parse_retry_after function
# =====================================================================

def test_parse_retry_after():
    """Test parsing retry-after from various Groq error message formats."""
    # Minutes and seconds
    assert parse_retry_after("Please try again in 6m16.272s") == 376.272
    assert parse_retry_after("Please try again in 1m30s") == 90.0
    assert parse_retry_after("Please try again in 0m5s") == 5.0
    
    # Seconds only
    assert parse_retry_after("Please try again in 30s") == 30.0
    assert parse_retry_after("Please try again in 5s") == 5.0
    
    # Integer seconds
    assert parse_retry_after("Please try again in 3s") == 3.0
    
    # No match
    assert parse_retry_after("Rate limit exceeded") is None
    assert parse_retry_after("") is None
    assert parse_retry_after("try again later") is None


# =====================================================================
# Test 2: LLMClient ainvoke with 429 handling
# =====================================================================

@pytest.mark.asyncio
async def test_llm_client_429_auto_retry(monkeypatch):
    """Test 429 with retry_after <= 20s: waits once and retries successfully."""
    # Ensure no provider fallback interferes with this unit test.
    monkeypatch.setattr("app.services.llm.client.get_settings", lambda: type("S", (), {
        "llm_provider": "nvidia", "nvidia_api_key": "test-key", "nvidia_model": "test-model",
        "nvidia_temperature": 0.0, "nvidia_max_tokens": 100, "nvidia_timeout": 30,
        "nvidia_base_url": "https://example.com/v1", "groq_api_key": "", "groq_model": "m",
        "groq_temperature": 0.0, "groq_max_tokens": 100, "groq_timeout": 30, "llm_fallback_provider": "none",
        "resolved_llm_fallback_provider": lambda self: "none",
    })())
    client = LLMClient(api_key="test-key", model="test-model")
    
    # Mock the underlying client
    mock_chat = AsyncMock()
    call_count = 0
    
    async def mock_ainvoke(messages):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # First call raises 429 with retry_after=3s
            raise Exception("429 Rate limit reached. Please try again in 3s")
        # Second call succeeds
        mock_response = MagicMock()
        mock_response.content = "Success after retry"
        return mock_response
    
    mock_chat.ainvoke = mock_ainvoke
    client._client = mock_chat
    
    # Should succeed after one retry
    result = await client.ainvoke([HumanMessage(content="test")])
    assert result == "Success after retry"
    assert call_count == 2


@pytest.mark.asyncio
async def test_llm_client_429_no_auto_retry(monkeypatch):
    """Test 429 with retry_after > 20s and no fallback: raises for HTTP 503 mapping."""
    monkeypatch.setattr("app.services.llm.client.get_settings", lambda: type("S", (), {
        "llm_provider": "nvidia", "nvidia_api_key": "test-key", "nvidia_model": "test-model",
        "nvidia_temperature": 0.0, "nvidia_max_tokens": 100, "nvidia_timeout": 30,
        "nvidia_base_url": "https://example.com/v1", "groq_api_key": "", "groq_model": "m",
        "groq_temperature": 0.0, "groq_max_tokens": 100, "groq_timeout": 30, "llm_fallback_provider": "none",
        "resolved_llm_fallback_provider": lambda self: "none",
    })())
    client = LLMClient(api_key="test-key", model="test-model")
    
    mock_chat = AsyncMock()
    async def mock_ainvoke(messages):
        raise Exception("429 Rate limit reached. Please try again in 6m16s")
    mock_chat.ainvoke = mock_ainvoke
    client._client = mock_chat
    
    # No fallback configured -> should raise (router maps to 503)
    with pytest.raises(Exception) as exc_info:
        await client.ainvoke([HumanMessage(content="test")])
    assert "429" in str(exc_info.value)


@pytest.mark.asyncio
async def test_llm_client_429_no_retry_after(monkeypatch):
    """Test 429 without parseable retry_after and no fallback: raises for HTTP 503 mapping."""
    monkeypatch.setattr("app.services.llm.client.get_settings", lambda: type("S", (), {
        "llm_provider": "nvidia", "nvidia_api_key": "test-key", "nvidia_model": "test-model",
        "nvidia_temperature": 0.0, "nvidia_max_tokens": 100, "nvidia_timeout": 30,
        "nvidia_base_url": "https://example.com/v1", "groq_api_key": "", "groq_model": "m",
        "groq_temperature": 0.0, "groq_max_tokens": 100, "groq_timeout": 30, "llm_fallback_provider": "none",
        "resolved_llm_fallback_provider": lambda self: "none",
    })())
    client = LLMClient(api_key="test-key", model="test-model")
    
    mock_chat = AsyncMock()
    async def mock_ainvoke(messages):
        raise Exception("429 Rate limit reached")
    mock_chat.ainvoke = mock_ainvoke
    client._client = mock_chat
    
    with pytest.raises(Exception, match="429"):
        await client.ainvoke([HumanMessage(content="test")])


# =====================================================================
# Test 3: History trimming (_build_messages)
# =====================================================================

def test_build_messages_keeps_tool_call_pairs():
    """Test that AIMessage with tool_calls stays with its ToolMessages."""
    state = BookingConversationState()
    state.messages = [
        HumanMessage(content="Hello"),
        AIMessage(content="", tool_calls=[{"name": "tool1", "args": {}, "id": "1"}]),
        ToolMessage(content="result1", tool_call_id="1"),
        ToolMessage(content="result2", tool_call_id="2"),  # This would be orphaned in real usage
        HumanMessage(content="Hi again"),
    ]
    
    messages = _build_messages(state)
    
    # Should include system prompt + all messages (under 12 limit)
    # The AIMessage with tool_calls and its ToolMessages should stay together
    ai_with_tools = [m for m in messages if isinstance(m, AIMessage) and m.tool_calls]
    tool_msgs = [m for m in messages if isinstance(m, ToolMessage)]
    
    assert len(ai_with_tools) == 1
    assert len(tool_msgs) == 2


def test_build_messages_no_leading_tool_message():
    """Test that trimmed history never starts with a ToolMessage."""
    state = BookingConversationState()
    # Simulate a case where trimming would leave a leading ToolMessage
    state.messages = [
        AIMessage(content="", tool_calls=[{"name": "tool1", "args": {}, "id": "1"}]),
        ToolMessage(content="result1", tool_call_id="1"),
        HumanMessage(content="Hello"),
    ]
    
    messages = _build_messages(state)
    
    # First message after system prompt should not be ToolMessage
    non_system = [m for m in messages if not isinstance(m, type(messages[0])) or m != messages[0]]
    # Actually, first message is always SystemMessage, check second
    assert not isinstance(messages[1], ToolMessage), "History should not start with ToolMessage"


def test_build_messages_respects_limit():
    """Test that message limit is respected."""
    state = BookingConversationState()
    # Create 20 messages
    state.messages = [HumanMessage(content=f"msg{i}") for i in range(20)]
    
    messages = _build_messages(state)
    
    # Should have system prompt + up to 12 messages
    assert len(messages) <= 13  # 1 system + 12 history


# =====================================================================
# Test 4: Tool call cap
# =====================================================================

@pytest.mark.asyncio
async def test_tool_call_cap_returns_sorry():
    """Test that exceeding tool call cap returns 'Sorry...' message."""
    state = BookingConversationState()
    state.turn_count = 1
    # Add 6 tool calls (at cap)
    for i in range(6):
        state.messages.append(
            AIMessage(content="", tool_calls=[{"name": f"tool{i}", "args": {}, "id": str(i)}])
        )
        state.messages.append(
            ToolMessage(content="result", tool_call_id=str(i))
        )
    
    # Mock LLM client (imported in graph from app.services.llm.client)
    with patch("app.services.llm.client.get_llm_client") as mock_get_client:
        mock_client = MagicMock()
        mock_client.client_with_tools = AsyncMock()
        mock_get_client.return_value = mock_client
        
        result = await chat_node(state)
        
        # Should return Command with "Sorry..." message
        assert isinstance(result, Command)
        assert result.goto == END
        assert len(result.update["messages"]) == 1
        assert "sorry" in result.update["messages"][0].content.lower()
        assert "went wrong" in result.update["messages"][0].content.lower()


# =====================================================================
# Test 5: Post-booking scenario - failed turn doesn't break next turn
# =====================================================================

@pytest.mark.asyncio
async def test_post_booking_failed_turn_recovers():
    """Test that a failed turn (after tools ran) doesn't break subsequent turns."""
    # This test uses the fake LLM approach from test_post_booking_fake.py
    # but verifies that state persists after a failure
    
    from app.agents.checkpointer import init_checkpointer
    from app.agents.graph import create_booking_graph
    
    # Initialize graph with in-memory checkpointer
    cp = await init_checkpointer()
    create_booking_graph(cp)
    
    session = f"test_recover_{int(asyncio.get_event_loop().time())}"
    
    # Create a fake LLM that fails on the 3rd call (simulating LLM error after tools ran)
    class FailingLLM:
        def __init__(self):
            self.call_count = 0
        
        async def ainvoke_with_tools(self, messages, operation="chat_with_tools"):
            self.call_count += 1
            if self.call_count == 3:
                # Fail on 3rd call (after some tools ran)
                error = RateLimitError(
                    message="Rate limit. Please try again in 30s",
                    response=MagicMock(status_code=429),
                    body={}
                )
                # Set retry_after so it propagates through the error handling
                error.retry_after = 30.0
                raise error
            # Return a tool call for first two calls
            if self.call_count == 1:
                return AIMessage(content="", tool_calls=[{"name": "register_user", "args": {"name": "Test", "phone": "123"}, "id": "1"}])
            return AIMessage(content="Success")
    
    fake_llm = FailingLLM()
    
    import app.services.llm.client as llm_client_module
    original_get_llm_client = llm_client_module.get_llm_client
    
    def mock_get_llm_client():
        mock_client = MagicMock()
        mock_client.ainvoke_with_tools = fake_llm.ainvoke_with_tools
        return mock_client
    
    llm_client_module.get_llm_client = mock_get_llm_client
    
    try:
        # First message - should succeed (register_user)
        result1 = await booking_agent.chat("My name is Test, 1234567890", session)
        assert "Success" in result1.get("response", "") or "Sorry" not in result1.get("response", "")
        
        # Second message - should fail with 429 (retry_after=30s > 20s)
        # This should raise and become HTTP 503 in the API
        try:
            result2 = await booking_agent.chat("provider 1", session)
            # If it doesn't raise, check it's a proper error response
            assert False, "Expected exception for rate limit"
        except RateLimitError as e:
            assert hasattr(e, "retry_after")
            assert e.retry_after == 30.0
        
        # Third message - should work again (state recovered)
        # Reset fake LLM to succeed
        fake_llm.call_count = 0
        
        result3 = await booking_agent.chat("provider 1", session)
        # Should get a normal response
        assert "Sorry" not in result3.get("response", "")
        
    finally:
        llm_client_module.get_llm_client = original_get_llm_client


# =====================================================================
# Test 6: Router error handling
# =====================================================================

async def _create_test_app_local(test_session_maker, **settings_overrides):
    """Create a fresh FastAPI app configured for testing with the test database."""
    import sys
    from app.core.config import get_settings
    
    # Apply settings overrides with sensible defaults for limit tests
    defaults = {
        "max_turns_per_session": 100,  # High default to avoid interfering with other limit tests
    }
    defaults.update(settings_overrides)
    
    # Get the current cached settings instance and apply overrides
    # Don't clear cache - we want to modify the existing instance
    settings = get_settings()
    original_values = {}
    for key, value in defaults.items():
        if hasattr(settings, key):
            original_values[key] = getattr(settings, key)
        setattr(settings, key, value)
    
    # Reload modules to pick up new settings (but NOT app.core.config - it holds the cache)
    # NOTE: Do NOT reload app.services.usage - it would override any patches on consume()
    import importlib
    import app.core.database as db_module
    importlib.reload(db_module)
    
    import app.core.rate_limiter as rl_module
    importlib.reload(rl_module)
    
    # Reload router modules (need to import the actual module, not the router object)
    import app.routers.agent as agent_module
    importlib.reload(sys.modules['app.routers.agent'])
    
    import app.routers.voice_token as voice_token_module
    importlib.reload(sys.modules['app.routers.voice_token'])
    
    import app.main as main_module
    importlib.reload(main_module)
    from app.main import app
    
    # Override the database dependency to use test session maker
    from app.core.database import get_db
    
    async def override_get_db():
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
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def noop_lifespan(app):
        yield
    app.router.lifespan_context = noop_lifespan
    
    # Store original values for cleanup
    app._test_settings_original = original_values
    
    return app


# =====================================================================
# Test 6: Router error handling
# =====================================================================

@pytest.mark.asyncio
async def test_router_429_returns_503_with_retry_after(test_session_maker):
    """Test that router returns 503 with retry_after detail for rate limits."""
    from app.routers.agent import chat_with_agent
    from fastapi import HTTPException, Request
    from pydantic import BaseModel
    from starlette.datastructures import Headers
    
    # Create test app
    app = await _create_test_app_local(
        test_session_maker,
        environment="production",
        internal_api_key="test-secret-key",
        use_memory_checkpointer="1",
    )
    
    class ChatRequest(BaseModel):
        message: str
        session_id: str
        user_id: int | None = None
        provider_id: int | None = None
        service_id: int | None = None
        channel: str = "text"
    
    # Create a mock Request object
    mock_request = Request(
        scope={
            "type": "http",
            "method": "POST",
            "path": "/agent/chat",
            "headers": Headers(),
            "client": ("127.0.0.1", 12345),
        }
    )
    
    # Mock booking_agent.chat to raise RateLimitError with retry_after
    with patch("app.routers.agent.booking_agent") as mock_agent:
        error = RateLimitError(
            message="Rate limit. Please try again in 30s",
            response=MagicMock(status_code=429),
            body={}
        )
        error.retry_after = 30.0
        mock_agent.chat = AsyncMock(side_effect=error)
        
        request = ChatRequest(message="test", session_id="test-session")
    
        # Use a real database session for the consume() call
        async with test_session_maker() as db:
            with pytest.raises(HTTPException) as exc_info:
                await chat_with_agent(
                    ChatRequest(message="test", session_id="test-session"),
                    http_request=Request(
                        scope={
                            "type": "http",
                            "method": "POST",
                            "path": "/agent/chat",
                            "headers": Headers(),
                            "client": ("127.0.0.1", 12345),
                        }
                    ),
                    db=db,
                )
        
        assert exc_info.value.status_code == 503
        assert "30 seconds" in exc_info.value.detail


@pytest.mark.asyncio
async def test_router_429_short_retry_returns_503_generic(test_session_maker):
    """Test that router returns generic 503 for short retry (auto-retried)."""
    from app.routers.agent import chat_with_agent
    from fastapi import HTTPException, Request
    from pydantic import BaseModel
    from starlette.datastructures import Headers
    
    # Create test app
    app = await _create_test_app_local(
        test_session_maker,
        environment="production",
        internal_api_key="test-secret-key",
        use_memory_checkpointer="1",
    )
    
    class ChatRequest(BaseModel):
        message: str
        session_id: str
        user_id: int | None = None
        provider_id: int | None = None
        service_id: int | None = None
        channel: str = "text"
    
    # Mock booking_agent.chat to raise RateLimitError with short retry_after
    # (This shouldn't happen since client auto-retries, but test anyway)
    with patch("app.routers.agent.booking_agent") as mock_agent:
        error = RateLimitError(
            message="Rate limit. Please try again in 5s",
            response=MagicMock(status_code=429),
            body={}
        )
        error.retry_after = 5.0
        mock_agent.chat = AsyncMock(side_effect=error)
        
        # Use a real database session for the consume() call
        async with test_session_maker() as db:
            with pytest.raises(HTTPException) as exc_info:
                await chat_with_agent(
                    ChatRequest(message="test", session_id="test-session"),
                    http_request=Request(
                        scope={
                            "type": "http",
                            "method": "POST",
                            "path": "/agent/chat",
                            "headers": Headers(),
                            "client": ("127.0.0.1", 12345),
                        }
                    ),
                    db=db,
                )
        
        assert exc_info.value.status_code == 503
        assert "5 seconds" in exc_info.value.detail


if __name__ == "__main__":
    pytest.main([__file__, "-v"])