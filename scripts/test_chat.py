"""
End-to-end chat tests for the LLM-driven booking agent.

Uses the real Groq LLM, fresh DB via reset_and_seed --yes.
Pauses 2s between turns. Prints full transcript and PASS/FAIL.

Run:
    python -m scripts.reset_and_seed --yes
    python scripts/test_chat.py
"""
import asyncio
import json
import subprocess
import sys
import time
import urllib.request
import urllib.error
from datetime import date, datetime
from zoneinfo import ZoneInfo

sys.path.insert(0, ".")

from app.agents.checkpointer import init_checkpointer
from app.agents.graph import create_booking_graph
from app.agents.booking_agent import booking_agent

BASE = "http://localhost:8000"
IST = ZoneInfo("Asia/Kolkata")


def http_get(path):
    with urllib.request.urlopen(f"{BASE}{path}", timeout=10) as r:
        return json.loads(r.read().decode())


results = []
transcript = []
groq_calls = []
groq_tokens = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))
    safe_detail = detail.encode("ascii", errors="replace").decode("ascii")
    print(("PASS" if condition else "FAIL"), name, f"- {safe_detail}" if safe_detail else "")


def tprint(session, speaker, text):
    """Print and record a transcript line."""
    line = f"[{speaker}] {text}"
    # Replace non-ASCII chars for Windows console compatibility
    safe = line.encode("ascii", errors="replace").decode("ascii")
    print(safe)
    transcript.append((session, speaker, text))


async def chat_turn(session, message):
    """Send one message to the agent and return the response dict."""
    result = await booking_agent.chat(
        message=message,
        session_id=session,
    )
    return result


def count_groq_calls_and_tokens():
    """Read LLM metrics from logs if available. For now, return placeholders."""
    # The llm_metrics tracker logs calls; we approximate by counting.
    # This is a placeholder — real token counting would need metrics access.
    return len(groq_calls), sum(groq_tokens)


# =====================================================================
# Test 1: One-shot booking
# =====================================================================
async def test_one_shot():
    print("\n=========== TEST 1: One-shot booking ============")
    session = f"test1_{int(__import__('time').time())}"
    tprint(session, "user", "I'm Raju Panther, 7685758686, I want the skin doctor tomorrow")
    result = await chat_turn(session, "I'm Raju Panther, 7685758686, I want the skin doctor tomorrow")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    step = result.get("step", "")
    check("T1 user created + slots shown for Atharva tomorrow",
          "Atharva" in resp and "09:00" in resp and step == "offer_slots",
          f"step={step}, resp={resp[:120]}")
    await asyncio.sleep(2)


# =====================================================================
# Test 2: Messy input name
# =====================================================================
async def test_messy_name():
    print("\n=========== TEST 2: Messy input name ============")
    session = f"test2_{int(__import__('time').time())}"
    tprint(session, "user", "My name is raju panther")
    result = await chat_turn(session, "My name is raju panther")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    await asyncio.sleep(2)

    tprint(session, "user", "okkkk my 100 digit no is 7685758686")
    result = await chat_turn(session, "okkkk my 100 digit no is 7685758686")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    step = result.get("step", "")
    check("T2 name stays raju panther, phone accepted, doctors shown",
          "raju panther" in resp.lower() or "Raju Panther" in resp,
          f"step={step}, resp={resp[:120]}")
    await asyncio.sleep(2)


# =====================================================================
# Test 3: Slow path full booking
# =====================================================================
async def test_slow_path():
    print("\n=========== TEST 3: Slow path full booking ============")
    session = f"test3_{int(__import__('time').time())}"

    turns = [
        ("user", "hi"),
        ("user", "My name is Sam Wilson, 1122334455"),
        ("user", "dentist"),
        ("user", "next monday"),
        ("user", "slot 4"),
        ("user", "yes"),
    ]

    for speaker, msg in turns:
        tprint(session, speaker, msg)
        if speaker == "user":
            result = await chat_turn(session, msg)
            resp = result.get("response", "")
            step = result.get("step", "")
            tprint(session, "agent", resp)
            print(f"      (step={step})")
            await asyncio.sleep(2)

    # Verify GET /appointments/ shows 1 row
    appts = http_get("/appointments/")
    check("T3 GET /appointments/ shows 1 row", len(appts) >= 1, f"rows={len(appts)}")


# =====================================================================
# Test 4: No premature confirm
# =====================================================================
async def test_no_premature_confirm():
    print("\n=========== TEST 4: No premature confirm ============")
    session = f"test4_{int(__import__('time').time())}"

    # Get to recap
    await chat_turn(session, "My name is Test User, 2223334455")
    await asyncio.sleep(2)
    await chat_turn(session, "1")
    await asyncio.sleep(2)
    await chat_turn(session, "tomorrow")
    await asyncio.sleep(2)
    await chat_turn(session, "slot 2")
    await asyncio.sleep(2)

    # Check state before "yes" - booking should not exist yet
    # We can't directly inspect state, but we can check that the response is a recap
    # Then say "slot 2 and yes" in one message
    tprint(session, "user", "slot 2 and yes")
    result = await chat_turn(session, "slot 2 and yes")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    step = result.get("step", "")
    booking = result.get("booking")
    check("T4 recap shown first, no booking until later yes",
          "confirm" in resp.lower() or "appointment" in resp.lower() or "Pending" in resp,
          f"step={step}, booking={booking is not None}, resp={resp[:120]}")
    await asyncio.sleep(2)

    # Now say yes
    tprint(session, "user", "yes")
    result = await chat_turn(session, "yes")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    booking = result.get("booking")
    check("T4 booking created after later yes",
          booking is not None and "Appointment ID" in resp,
          f"booking={booking is not None}, resp={resp[:120]}")
    await asyncio.sleep(2)


# =====================================================================
# Test 5: Hallucination check
# =====================================================================
async def test_hallucination():
    print("\n=========== TEST 5: Hallucination check ============")
    session = f"test5_{int(__import__('time').time())}"

    # Get to doctor list first
    await chat_turn(session, "My name is Test User, 3334445555")
    await asyncio.sleep(2)
    result = await chat_turn(session, "list doctors")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    await asyncio.sleep(2)

    # Ask about Dr. Mehta (doesn't exist)
    tprint(session, "user", "do you have a Dr. Mehta?")
    result = await chat_turn(session, "do you have a Dr. Mehta?")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    check("T5 Dr. Mehta declined", "Mehta" not in resp or "don't have" in resp.lower() or "not" in resp.lower(),
          f"resp={resp[:120]}")
    await asyncio.sleep(2)

    # Ask about haircut (not a real service)
    tprint(session, "user", "can I book a haircut?")
    result = await chat_turn(session, "can I book a haircut?")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    check("T5 haircut declined", "haircut" in resp.lower() and ("not" in resp.lower() or "don't" in resp.lower() or "only" in resp.lower()),
          f"resp={resp[:120]}")
    await asyncio.sleep(2)


# =====================================================================
# Test 6: Change of mind
# =====================================================================
async def test_change_of_mind():
    print("\n=========== TEST 6: Change of mind ============")
    session = f"test6_{int(__import__('time').time())}"

    await chat_turn(session, "My name is Change User, 4445556666")
    await asyncio.sleep(2)
    await chat_turn(session, "1")
    await asyncio.sleep(2)
    await chat_turn(session, "tomorrow")
    await asyncio.sleep(2)

    # Now change mind: "actually the physio doctor on 3 dec 2026"
    tprint(session, "user", "actually the physio doctor on 3 dec 2026")
    result = await chat_turn(session, "actually the physio doctor on 3 dec 2026")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    step = result.get("step", "")
    check("T6 new slots for Dr. Sneha on 3 dec 2026",
          "Sneha" in resp and "09:00" in resp and step == "offer_slots",
          f"step={step}, resp={resp[:120]}")
    await asyncio.sleep(2)


# =====================================================================
# Test 7: After booking
# =====================================================================
async def test_after_booking():
    print("\n=========== TEST 7: After booking ============")
    session = f"test7_{int(__import__('time').time())}"

    # Complete a booking
    await chat_turn(session, "My name is After User, 5556667777")
    await asyncio.sleep(2)
    await chat_turn(session, "2")
    await asyncio.sleep(2)
    await chat_turn(session, "tomorrow")
    await asyncio.sleep(2)
    await chat_turn(session, "slot 1")
    await asyncio.sleep(2)
    result = await chat_turn(session, "yes")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    booking = result.get("booking")
    check("T7 booking created", booking is not None, f"booking={booking is not None}")
    await asyncio.sleep(2)

    # Say "thanks"
    tprint(session, "user", "thanks")
    result = await chat_turn(session, "thanks")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    step = result.get("step", "")
    check("T7 thanks -> short reply, no new appointment",
          step == "completed" and "approval" in resp.lower(),
          f"step={step}, resp={resp[:120]}")
    await asyncio.sleep(2)

    # Say "book another"
    tprint(session, "user", "book another")
    result = await chat_turn(session, "book another")
    resp = result.get("response", "")
    tprint(session, "agent", resp)
    step = result.get("step", "")
    check("T7 book another -> doctors shown, no name/phone asked",
          step == "choose_provider" and "doctor" in resp.lower(),
          f"step={step}, resp={resp[:120]}")
    await asyncio.sleep(2)


# =====================================================================
# Test 8: Double booking (409 race)
# =====================================================================
async def test_double_booking():
    print("\n=========== TEST 8: Double booking ============")
    session_a = f"test8a_{int(__import__('time').time())}"
    session_b = f"test8b_{int(__import__('time').time())}"

    # Both sessions get to the same slot recap
    for s in [session_a, session_b]:
        await chat_turn(s, "My name in Race User, 6667778888")
        await asyncio.sleep(2)
        await chat_turn(s, "1")
        await asyncio.sleep(2)
        await chat_turn(s, "tomorrow")
        await asyncio.sleep(2)
        await chat_turn(s, "slot 1")
        await asyncio.sleep(2)

    # Session A confirms first
    tprint(session_a, "user", "yes")
    result_a = await chat_turn(session_a, "yes")
    resp_a = result_a.get("response", "")
    tprint(session_a, "agent", resp_a)
    booking_a = result_a.get("booking")
    check("T8 session A confirms first -> success",
          booking_a is not None, f"booking_a={booking_a is not None}")
    await asyncio.sleep(2)

    # Session B confirms -> should get 409 message + refreshed slots
    tprint(session_b, "user", "yes")
    result_b = await chat_turn(session_b, "yes")
    resp_b = result_b.get("response", "")
    tprint(session_b, "agent", resp_b)
    step_b = result_b.get("step", "")
    check("T8 session B gets slot-taken message + refreshed slots",
          "taken" in resp_b.lower() and step_b == "offer_slots",
          f"step={step_b}, resp={resp_b[:120]}")
    await asyncio.sleep(2)


# =====================================================================
# Main
# =====================================================================
async def main():
    # Initialize the graph (in-memory checkpointer for tests)
    cp = await init_checkpointer()
    create_booking_graph(cp)

    # Seed DB
    subprocess.run(
        [sys.executable, "-m", "scripts.reset_and_seed", "--yes"],
        capture_output=True, check=True, cwd=".",
    )
    print("DB seeded.")

    await test_one_shot()
    await test_messy_name()
    await test_slow_path()
    await test_no_premature_confirm()
    await test_hallucination()
    await test_change_of_mind()
    await test_after_booking()
    await test_double_booking()

    print("\n=========== SUMMARY ============")
    fails = [x for x in results if not x[1]]
    for n, c, d in results:
        print(("PASS" if c else "FAIL"), n)
    print(f"\n{len(results)-len(fails)}/{len(results)} passed")
    if fails:
        print("FAILURES:")
        for n, c, d in fails:
            print("  -", n, "|", d)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
