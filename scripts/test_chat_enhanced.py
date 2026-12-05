"""
Enhanced chat tests for the LLM-driven booking agent.

Tests 1, 3, 4, 6 only. Fresh DB via reset_and_seed --yes.
2s pause between turns. Prints every turn as USER: / AGENT: full text,
tools called each turn with arguments, and token usage per turn.
No code changes to the agent - instrumentation via monkey-patching
the LLM client's ainvoke method.
"""
import asyncio
import json
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, ".")

from app.agents.checkpointer import init_checkpointer
from app.agents.graph import create_booking_graph
from app.agents.booking_agent import booking_agent
from app.services.llm.client import get_llm_client

BASE = "http://localhost:8000"
IST = ZoneInfo("Asia/Kolkata")


def http_get(path):
    with urllib.request.urlopen(f"{BASE}{path}", timeout=10) as r:
        return json.loads(r.read().decode())


results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))
    safe_detail = detail.encode("ascii", errors="replace").decode("ascii")
    print(("PASS" if condition else "FAIL"), name, f"- {safe_detail}" if safe_detail else "")


def safe_print(text):
    """Print text with non-ASCII chars replaced for Windows console."""
    safe = text.encode("ascii", errors="replace").decode("ascii")
    print(safe)


class LLMWrapper:
    """Wraps the tool-bound LLM to capture tokens and tool calls."""

    def __init__(self, wrapped):
        self._wrapped = wrapped
        self.llm_calls = 0
        self.llm_tokens = 0
        self.tool_calls = []

    async def ainvoke(self, messages, **kwargs):
        self.llm_calls += 1
        response = await self._wrapped.ainvoke(messages, **kwargs)
        # Capture token usage from response metadata
        try:
            if hasattr(response, "usage_metadata") and response.usage_metadata:
                self.llm_tokens += response.usage_metadata.get("total_tokens", 0)
            elif hasattr(response, "generations"):
                for gen in response.generations:
                    msg = gen.message
                    if hasattr(msg, "usage_metadata") and msg.usage_metadata:
                        self.llm_tokens += msg.usage_metadata.get("total_tokens", 0)
        except Exception:
            pass
        # Capture tool calls from the AIMessage
        try:
            if hasattr(response, "tool_calls") and response.tool_calls:
                for tc in response.tool_calls:
                    name = tc.get("name", "unknown") if isinstance(tc, dict) else getattr(tc, "name", "unknown")
                    args = tc.get("args", {}) if isinstance(tc, dict) else getattr(tc, "args", {})
                    self.tool_calls.append((name, args))
        except Exception:
            pass
        return response


class GroqInstrumentor:
    """Wraps get_llm_client().client_with_tools to return an instrumented wrapper."""

    def __init__(self):
        self._orig_get_llm_client = None
        self._wrappers = []  # list of LLMWrapper

    def install(self):
        from app.services.llm import client as client_module
        self._orig_get_llm_client = client_module.get_llm_client

        def patched_get_llm_client():
            orig = self._orig_get_llm_client()
            client_with_tools = orig.client_with_tools
            wrapper = LLMWrapper(client_with_tools)
            self._wrappers.append(wrapper)

            class ClientWrapper:
                """Wraps LLMClient to intercept client_with_tools access."""
                def __init__(self, orig_client, wrapper):
                    self._orig = orig_client
                    self._wrapper = wrapper

                @property
                def client(self):
                    return self._orig.client

                @property
                def client_with_tools(self):
                    return self._wrapper

            return ClientWrapper(orig, wrapper)

        client_module.get_llm_client = patched_get_llm_client

    def uninstall(self):
        if self._orig_get_llm_client is not None:
            from app.services.llm import client as client_module
            client_module.get_llm_client = self._orig_get_llm_client

    def stats(self):
        """Return cumulative (calls, tokens, tool_calls) across all wrappers."""
        calls = sum(w.llm_calls for w in self._wrappers)
        tokens = sum(w.llm_tokens for w in self._wrappers)
        tool_calls = []
        for w in self._wrappers:
            tool_calls.extend(w.tool_calls)
        return calls, tokens, tool_calls


async def chat_turn(session, message, instr: GroqInstrumentor):
    """Send one message to the agent and return the response dict plus call stats."""
    calls_before, tokens_before, tools_before = instr.stats()
    result = await booking_agent.chat(
        message=message,
        session_id=session,
    )
    calls, tokens, tool_calls = instr.stats()
    calls = calls - calls_before
    tokens = tokens - tokens_before
    tool_calls = tool_calls[len(tools_before):]
    return result, calls, tokens, tool_calls


async def run_tests():
    cp = await init_checkpointer()
    create_booking_graph(cp)

    subprocess.run(
        [sys.executable, "-m", "scripts.reset_and_seed", "--yes"],
        capture_output=True, check=True, cwd=".",
    )
    print("DB seeded.")

    await test_one_shot()
    await test_slow_path()
    await test_no_premature_confirm()
    await test_change_of_mind()

    print("\n=========== SUMMARY ============")
    fails = [x for x in results if not x[1]]
    for n, c, d in results:
        print(("PASS" if c else "FAIL"), n)
    print(f"\n{len(results)-len(fails)}/{len(results)} passed")
    if fails:
        sys.exit(1)


async def test_one_shot():
    print("\n=========== TEST 1: One-shot booking ============")
    session = f"test1_{int(time.time())}"
    instr = GroqInstrumentor()
    instr.install()
    try:
        msg = "I'm Raju Panther, 7685758686, I want the skin doctor tomorrow"
        print(f"USER: {msg}")
        result, calls, tokens, tool_calls = await chat_turn(session, msg, instr)
        resp = result.get("response", "")
        safe_print(f"AGENT: {resp}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        step = result.get("step", "")
        check("T1 user created + slots shown for Atharva tomorrow",
              "Atharva" in resp and "09:00" in resp and step == "offer_slots",
              f"step={step}")
    finally:
        instr.uninstall()
    await asyncio.sleep(2)


async def test_slow_path():
    print("\n=========== TEST 3: Slow path full booking ============")
    session = f"test3_{int(time.time())}"
    total_calls = 0
    total_tokens = 0

    instr = GroqInstrumentor()
    instr.install()
    try:
        turns = [
            "hi",
            "My name is Sam Wilson, 1122334455",
            "dentist",
            "next monday",
            "slot 4",
            "yes",
        ]

        turn_num = 0
        for msg in turns:
            turn_num += 1
            print(f"USER: {msg}")
            result, calls, tokens, tool_calls = await chat_turn(session, msg, instr)
            total_calls += calls
            total_tokens += tokens

            resp = result.get("response", "")
            step = result.get("step", "")
            safe_print(f"AGENT: {resp}")
            print(f"  LLM calls: {calls}, tokens: {tokens}")
            print(f"  Tools: {tool_calls}")
            print(f"  (step={step})")
            await asyncio.sleep(2)

        appts = http_get("/appointments/")
        check("T3 GET /appointments/ shows 1 row", len(appts) >= 1, f"rows={len(appts)}")
        print(f"  T3 total LLM calls: {total_calls}, total tokens: {total_tokens}")
    finally:
        instr.uninstall()


async def test_no_premature_confirm():
    print("\n=========== TEST 4: No premature confirm ============")
    session = f"test4_{int(time.time())}"
    total_calls = 0
    total_tokens = 0

    instr = GroqInstrumentor()
    instr.install()
    try:
        print(f"USER: My name is Test User, 2223334455")
        result, calls, tokens, tool_calls = await chat_turn(session, "My name is Test User, 2223334455", instr)
        total_calls += calls
        total_tokens += tokens
        safe_print(f"AGENT: {result.get('response','')}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        await asyncio.sleep(2)

        print(f"USER: 1")
        result, calls, tokens, tool_calls = await chat_turn(session, "1", instr)
        total_calls += calls
        total_tokens += tokens
        safe_print(f"AGENT: {result.get('response','')}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        await asyncio.sleep(2)

        print(f"USER: tomorrow")
        result, calls, tokens, tool_calls = await chat_turn(session, "tomorrow", instr)
        total_calls += calls
        total_tokens += tokens
        safe_print(f"AGENT: {result.get('response','')}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        await asyncio.sleep(2)

        print(f"USER: slot 2")
        result, calls, tokens, tool_calls = await chat_turn(session, "slot 2", instr)
        total_calls += calls
        total_tokens += tokens
        resp = result.get("response", "")
        safe_print(f"AGENT: {resp}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        await asyncio.sleep(2)

        booking_before = result.get("booking")
        check("T4 no booking before separate yes",
              booking_before is None,
              f"booking_before={booking_before is not None}")

        print(f"USER: slot 2 and yes")
        result, calls, tokens, tool_calls = await chat_turn(session, "slot 2 and yes", instr)
        total_calls += calls
        total_tokens += tokens
        resp = result.get("response", "")
        safe_print(f"AGENT: {resp}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        booking = result.get("booking")
        step = result.get("step", "")
        check("T4 recap shown first, no booking until later yes",
              ("confirm" in resp.lower() or "appointment" in resp.lower() or "Pending" in resp) and booking is None,
              f"step={step}, booking={booking is not None}")
        await asyncio.sleep(2)

        print(f"USER: yes")
        result, calls, tokens, tool_calls = await chat_turn(session, "yes", instr)
        total_calls += calls
        total_tokens += tokens
        resp = result.get("response", "")
        safe_print(f"AGENT: {resp}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        booking = result.get("booking")
        check("T4 booking created after later yes",
              booking is not None and "Appointment ID" in resp,
              f"booking={booking is not None}")
        await asyncio.sleep(2)
        print(f"  T4 total LLM calls: {total_calls}, total tokens: {total_tokens}")
    finally:
        instr.uninstall()


async def test_change_of_mind():
    print("\n=========== TEST 6: Change of mind ============")
    session = f"test6_{int(time.time())}"
    total_calls = 0
    total_tokens = 0

    instr = GroqInstrumentor()
    instr.install()
    try:
        print(f"USER: My name is Change User, 4445556666")
        result, calls, tokens, tool_calls = await chat_turn(session, "My name is Change User, 4445556666", instr)
        total_calls += calls
        total_tokens += tokens
        safe_print(f"AGENT: {result.get('response','')}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        await asyncio.sleep(2)

        print(f"USER: 1")
        result, calls, tokens, tool_calls = await chat_turn(session, "1", instr)
        total_calls += calls
        total_tokens += tokens
        safe_print(f"AGENT: {result.get('response','')}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        await asyncio.sleep(2)

        print(f"USER: tomorrow")
        result, calls, tokens, tool_calls = await chat_turn(session, "tomorrow", instr)
        total_calls += calls
        total_tokens += tokens
        safe_print(f"AGENT: {result.get('response','')}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        await asyncio.sleep(2)

        print(f"USER: actually the physio doctor on 3 dec 2026")
        result, calls, tokens, tool_calls = await chat_turn(session, "actually the physio doctor on 3 dec 2026", instr)
        total_calls += calls
        total_tokens += tokens
        resp = result.get("response", "")
        safe_print(f"AGENT: {resp}")
        print(f"  LLM calls: {calls}, tokens: {tokens}")
        print(f"  Tools: {tool_calls}")
        step = result.get("step", "")
        check("T6 new slots for Dr. Sneha on 3 dec 2026",
              "Sneha" in resp and "09:00" in resp and step == "offer_slots",
              f"step={step}")
        await asyncio.sleep(2)
        print(f"  T6 total LLM calls: {total_calls}, total tokens: {total_tokens}")
    finally:
        instr.uninstall()


if __name__ == "__main__":
    asyncio.run(run_tests())
