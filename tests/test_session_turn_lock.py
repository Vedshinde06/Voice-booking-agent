"""
One turn at a time per session: BookingAgent.chat holds a per-session lock
from the first state read until the new state is saved.

A fake graph (in-memory store, configurable delay) stands in for LangGraph:
no model, no DB, no network.
"""
import asyncio
import logging
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

import sys

import app.agents.graph as graph_module
from app.agents.booking_agent import BookingAgent
from app.agents.session_lock import SessionTurnLocks, session_turn_locks

# app.agents re-exports the booking_agent instance under the module's name.
booking_agent_module = sys.modules["app.agents.booking_agent"]


class FakeGraph:
    """aget_state / ainvoke over an in-memory store, with a delay per turn."""

    def __init__(self, delay: float = 0.2):
        self.delay = delay
        self.store: dict[str, dict] = {}
        self.events: list[tuple[str, str]] = []  # (event, message)
        self.seen: dict[str, dict] = {}  # message -> what the turn saw at its start

    @staticmethod
    def _tid(config):
        return config["configurable"]["thread_id"]

    async def aget_state(self, config):
        return SimpleNamespace(values=dict(self.store.get(self._tid(config), {})))

    async def ainvoke(self, state, config):
        message = state.messages[-1].content
        self.events.append(("start", message))
        self.seen[message] = {
            "turn_count": state.turn_count,
            "history": [m.content for m in state.messages[:-1]],
        }
        try:
            await asyncio.sleep(self.delay)
            if message == "boom":
                raise RuntimeError("graph failed")
            state.messages.append(AIMessage(content=f"reply to {message}"))
            values = dict(state)
            self.store[self._tid(config)] = values  # "checkpoint saved"
            return values
        finally:
            self.events.append(("end", message))


@pytest.fixture
def fake_graph(monkeypatch):
    graph = FakeGraph()
    monkeypatch.setattr(graph_module, "booking_graph", graph)
    return graph


@pytest.mark.asyncio
async def test_overlapping_turns_run_in_order_and_second_sees_first_state(fake_graph):
    agent = BookingAgent()
    first = asyncio.create_task(agent.chat("first", "sess-overlap", channel="voice"))
    await asyncio.sleep(0.05)  # first is inside the graph
    second = asyncio.create_task(agent.chat("second", "sess-overlap", channel="voice"))
    r1, r2 = await asyncio.gather(first, second)

    assert fake_graph.events == [
        ("start", "first"), ("end", "first"), ("start", "second"), ("end", "second"),
    ]
    assert fake_graph.seen["second"]["turn_count"] == 2
    assert fake_graph.seen["second"]["history"] == ["first", "reply to first"]
    assert r1["response"] == "reply to first"
    assert r2["response"] == "reply to second"
    assert len(session_turn_locks) == 0


@pytest.mark.asyncio
async def test_chat_channel_is_serialised_too(fake_graph):
    agent = BookingAgent()
    first = asyncio.create_task(agent.chat("first", "sess-text", channel="text"))
    await asyncio.sleep(0.05)
    second = asyncio.create_task(agent.chat("second", "sess-text", channel="text"))
    await asyncio.gather(first, second)

    assert [e for e, _ in fake_graph.events] == ["start", "end", "start", "end"]
    assert fake_graph.seen["second"]["turn_count"] == 2


@pytest.mark.asyncio
async def test_different_sessions_run_in_parallel(fake_graph):
    agent = BookingAgent()
    loop = asyncio.get_running_loop()
    started = loop.time()
    await asyncio.gather(
        agent.chat("a", "sess-par-a", channel="voice"),
        agent.chat("b", "sess-par-b", channel="voice"),
    )
    elapsed = loop.time() - started

    assert [e for e, _ in fake_graph.events[:2]] == ["start", "start"]
    assert elapsed < fake_graph.delay * 1.8  # not one after the other
    assert len(session_turn_locks) == 0


@pytest.mark.asyncio
async def test_wait_timeout_fails_open(fake_graph, monkeypatch, caplog):
    monkeypatch.setattr(booking_agent_module, "TURN_LOCK_TIMEOUT_SECONDS", 0.05)
    fake_graph.delay = 0.4
    caplog.set_level(logging.INFO, logger="app.agents.session_lock")
    agent = BookingAgent()

    first = asyncio.create_task(agent.chat("first", "sess-timeout", channel="voice"))
    await asyncio.sleep(0.02)
    second = asyncio.create_task(agent.chat("second", "sess-timeout", channel="voice"))
    await asyncio.gather(first, second)

    # The second turn gave up waiting and ran while the first was still going.
    assert fake_graph.events[:2] == [("start", "first"), ("start", "second")]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].getMessage().startswith(
        "turn lock wait timed out, continuing without lock: waited_ms="
    )
    assert len(session_turn_locks) == 0


@pytest.mark.asyncio
async def test_lock_released_after_exception(fake_graph):
    agent = BookingAgent()
    with pytest.raises(RuntimeError, match="graph failed"):
        await agent.chat("boom", "sess-exc", channel="voice")
    assert len(session_turn_locks) == 0

    fake_graph.delay = 0.0
    r = await asyncio.wait_for(agent.chat("after", "sess-exc", channel="voice"), timeout=1)
    assert r["response"] == "reply to after"


@pytest.mark.asyncio
async def test_lock_released_when_holder_is_cancelled(fake_graph):
    agent = BookingAgent()
    fake_graph.delay = 5.0
    holder = asyncio.create_task(agent.chat("first", "sess-cancel", channel="voice"))
    await asyncio.sleep(0.05)
    holder.cancel()
    with pytest.raises(asyncio.CancelledError):
        await holder
    assert len(session_turn_locks) == 0

    fake_graph.delay = 0.0
    r = await asyncio.wait_for(agent.chat("after", "sess-cancel", channel="voice"), timeout=1)
    assert r["response"] == "reply to after"


@pytest.mark.asyncio
async def test_waiter_cancelled_while_waiting_leaves_no_entry(fake_graph):
    agent = BookingAgent()
    holder = asyncio.create_task(agent.chat("first", "sess-wcancel", channel="voice"))
    await asyncio.sleep(0.05)
    waiter = asyncio.create_task(agent.chat("second", "sess-wcancel", channel="voice"))
    await asyncio.sleep(0.05)
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    await holder

    assert ("start", "second") not in fake_graph.events
    assert len(session_turn_locks) == 0


@pytest.mark.asyncio
async def test_registry_does_not_grow_after_sessions_finish(fake_graph):
    agent = BookingAgent()
    fake_graph.delay = 0.0
    await asyncio.gather(*(agent.chat("hi", f"sess-many-{i:03d}", channel="voice") for i in range(50)))
    for i in range(50):
        await agent.chat("again", f"sess-many-{i:03d}", channel="text")
    assert len(session_turn_locks) == 0


@pytest.mark.asyncio
async def test_waited_log_line_has_no_personal_data(fake_graph, caplog):
    caplog.set_level(logging.INFO, logger="app.agents.session_lock")
    agent = BookingAgent()
    first = asyncio.create_task(agent.chat("Vedant 9876543210", "sess-log-xyz", channel="voice"))
    await asyncio.sleep(0.05)
    await asyncio.gather(first, agent.chat("second", "sess-log-xyz", channel="voice"))

    lines = [r.getMessage() for r in caplog.records if r.name == "app.agents.session_lock"]
    assert len(lines) == 1
    assert lines[0].startswith("turn waited for previous turn, waited_ms=")
    assert int(lines[0].rsplit("=", 1)[1]) >= 50
    assert "sess-log" not in lines[0] and "Vedant" not in lines[0]


@pytest.mark.asyncio
async def test_uncontended_turn_logs_nothing(fake_graph, caplog):
    caplog.set_level(logging.INFO, logger="app.agents.session_lock")
    await BookingAgent().chat("solo", "sess-solo", channel="voice")
    assert not [r for r in caplog.records if r.name == "app.agents.session_lock"]


@pytest.mark.asyncio
async def test_registry_unit_three_waiters_fifo():
    locks = SessionTurnLocks()
    order: list[int] = []

    async def turn(i):
        async with locks.hold("s", timeout=2) as held:
            assert held
            order.append(i)
            await asyncio.sleep(0.01)

    tasks = []
    for i in range(3):
        tasks.append(asyncio.create_task(turn(i)))
        await asyncio.sleep(0)
    await asyncio.gather(*tasks)
    assert order == [0, 1, 2]
    assert len(locks) == 0
