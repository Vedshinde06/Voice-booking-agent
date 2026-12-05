"""
Tests for the booking tools in app/tools/booking_tools.py.

Invokes the tools directly with a state dict against a fresh seeded DB.
No LLM is called.

Run:
    python -m scripts.reset_and_seed --yes
    python scripts/test_tools.py
"""
import asyncio
import json
import subprocess
import sys
import urllib.request
import urllib.error
from datetime import date, time as dtime
from zoneinfo import ZoneInfo

sys.path.insert(0, ".")

from app.tools.booking_tools import (
    register_user, list_providers, check_availability, propose_booking, confirm_booking,
)
from app.agents.state import BookingConversationState

BASE = "http://localhost:8000"
IST = ZoneInfo("Asia/Kolkata")


def http_get(path):
    with urllib.request.urlopen(f"{BASE}{path}", timeout=10) as r:
        return json.loads(r.read().decode())


def get_ai_msg(result):
    """Extract the last AI message content from a Command result."""
    update = result.update if hasattr(result, "update") else result
    msgs = update.get("messages", []) if isinstance(update, dict) else []
    if msgs:
        last = msgs[-1]
        if hasattr(last, "content"):
            return last.content
        if isinstance(last, dict):
            return last.get("content", "")
    return ""


results = []


def check(name, condition, detail=""):
    results.append((name, bool(condition), detail))
    print(("PASS" if condition else "FAIL"), name, f"- {detail}" if detail else "")


async def call(tool, **kwargs):
    """Call a tool's underlying coroutine directly and apply state updates."""
    state = kwargs.get("state")
    result = await tool.coroutine(**kwargs)
    # Apply state updates from Command to the state object
    if state is not None and hasattr(result, "update"):
        for key, value in result.update.items():
            if key != "messages":
                setattr(state, key, value)
    return result


def make_state(**overrides):
    return BookingConversationState(**overrides)


async def test_register_user():
    print("\n--- register_user ---")

    # 1a: Create new user
    s = make_state()
    result = await call(register_user, name="raju panther", phone="7685758686",
                        tool_call_id="tc1", state=s)
    ai_msg = get_ai_msg(result)
    check("1a register_user creates raju panther",
          s.user_id is not None and s.user_name == "raju panther" and s.user_phone == "7685758686",
          f"user_id={s.user_id}, name={s.user_name}, msg={ai_msg[:60]}")

    # 1b: Same phone again reuses it (DB name kept)
    result = await call(register_user, name="different name", phone="7685758686",
                        tool_call_id="tc2", state=s)
    ai_msg = get_ai_msg(result)
    check("1b same phone reuses existing user (keeps DB name)",
          s.user_name == "raju panther" and "Welcome back" in ai_msg,
          f"name={s.user_name}, msg={ai_msg[:60]}")

    # 2a: Name with digits -> ERROR
    s2 = make_state()
    result = await call(register_user, name="okkkk my 100 digit no is", phone="7685758687",
                        tool_call_id="tc3", state=s2)
    ai_msg = get_ai_msg(result)
    check("2a name with digits -> ERROR",
          ai_msg.startswith("ERROR:") and s2.user_id is None,
          f"msg={ai_msg[:80]}")

    # 2b: Short phone -> ERROR
    s3 = make_state()
    result = await call(register_user, name="valid name", phone="12345",
                        tool_call_id="tc4", state=s3)
    ai_msg = get_ai_msg(result)
    check("2b phone 12345 -> ERROR",
          ai_msg.startswith("ERROR:") and "10 digits" in ai_msg,
          f"msg={ai_msg[:80]}")


async def test_check_availability():
    print("\n--- check_availability ---")

    # 3a: check_availability before registering -> ERROR
    s = make_state()
    result = await call(check_availability, provider_id=1, date_text="tomorrow",
                        tool_call_id="tc5", state=s)
    ai_msg = get_ai_msg(result)
    check("3a check_availability before register -> ERROR",
          ai_msg.startswith("ERROR:") and "register" in ai_msg.lower(),
          f"msg={ai_msg[:80]}")

    # Register first for subsequent tests
    s = make_state()
    await call(register_user, name="test user", phone="1112223333",
               tool_call_id="tc6", state=s)

    # 3b: provider 9 -> ERROR listing valid ids
    result = await call(check_availability, provider_id=9, date_text="tomorrow",
                        tool_call_id="tc7", state=s)
    ai_msg = get_ai_msg(result)
    check("3b provider 9 -> ERROR listing valid ids",
          ai_msg.startswith("ERROR:") and "1" in ai_msg and "2" in ai_msg and "3" in ai_msg,
          f"msg={ai_msg[:80]}")

    # 4a: provider 3, tomorrow -> numbered slots
    result = await call(check_availability, provider_id=3, date_text="tomorrow",
                        tool_call_id="tc8", state=s)
    ai_msg = get_ai_msg(result)
    check("4a check_availability(3, tomorrow) -> slots",
          s.provider_id == 3 and s.service_id == 3 and len(s.offered_slots) > 0,
          f"provider_id={s.provider_id}, service_id={s.service_id}, slots={len(s.offered_slots)}")
    check("4a slot list is numbered",
          "1." in ai_msg and "IST" in ai_msg,
          f"msg={ai_msg[:80]}")
    check("4a selected_slot cleared",
          s.selected_slot is None,
          f"selected_slot={s.selected_slot}")

    # 5a: past date -> ERROR
    result = await call(check_availability, provider_id=3, date_text="2020-01-01",
                        tool_call_id="tc9", state=s)
    ai_msg = get_ai_msg(result)
    check("5a past date 2020-01-01 -> ERROR",
          ai_msg.startswith("ERROR:") and ("past" in ai_msg.lower() or "passed" in ai_msg.lower()),
          f"msg={ai_msg[:80]}")

    # 5b: unparseable date -> ERROR
    result = await call(check_availability, provider_id=3, date_text="blah",
                        tool_call_id="tc10", state=s)
    ai_msg = get_ai_msg(result)
    check("5b blah -> unparseable ERROR",
          ai_msg.startswith("ERROR:") and ("couldn't understand" in ai_msg or "understand" in ai_msg),
          f"msg={ai_msg[:80]}")


async def test_propose_booking():
    print("\n--- propose_booking ---")

    s = make_state()
    await call(register_user, name="test user", phone="4445556666",
               tool_call_id="tc11", state=s)
    await call(check_availability, provider_id=3, date_text="tomorrow",
               tool_call_id="tc12", state=s)

    # 6a: propose_booking(0) -> ERROR
    result = await call(propose_booking, slot_number=0, tool_call_id="tc13", state=s)
    ai_msg = get_ai_msg(result)
    check("6a propose_booking(0) -> ERROR",
          ai_msg.startswith("ERROR:") and s.selected_slot is None,
          f"msg={ai_msg[:80]}")

    # 6b: propose_booking(99) -> ERROR
    result = await call(propose_booking, slot_number=99, tool_call_id="tc14", state=s)
    ai_msg = get_ai_msg(result)
    check("6b propose_booking(99) -> ERROR",
          ai_msg.startswith("ERROR:") and s.selected_slot is None,
          f"msg={ai_msg[:80]}")

    # 6c: propose_booking(2) -> recap with Dr. Atharva Jadhav
    result = await call(propose_booking, slot_number=2, tool_call_id="tc15", state=s)
    ai_msg = get_ai_msg(result)
    check("6c propose_booking(2) -> recap",
          s.selected_slot is not None and "Atharva Jadhav" in ai_msg,
          f"selected_slot={s.selected_slot}, msg={ai_msg[:100]}")


async def test_confirm_booking():
    print("\n--- confirm_booking ---")

    # 7a: confirm without proposing -> ERROR (fresh state)
    s2 = make_state()
    result = await call(confirm_booking, tool_call_id="tc19", state=s2)
    ai_msg = get_ai_msg(result)
    check("7a confirm without proposing -> ERROR",
          ai_msg.startswith("ERROR:") and s2.booking is None,
          f"msg={ai_msg[:80]}")

    # 7b: confirm with proposal -> success
    s = make_state()
    await call(register_user, name="confirm user", phone="7778889999",
               tool_call_id="tc16", state=s)
    await call(check_availability, provider_id=1, date_text="tomorrow",
               tool_call_id="tc17", state=s)
    await call(propose_booking, slot_number=1, tool_call_id="tc18", state=s)

    result = await call(confirm_booking, tool_call_id="tc20", state=s)
    ai_msg = get_ai_msg(result)
    check("7b confirm with proposal -> success",
          s.booking is not None and "Appointment ID" in ai_msg and "Pending doctor approval" in ai_msg,
          f"booking={s.booking}, msg={ai_msg[:100]}")
    check("7b state cleared except user",
          s.provider_id is None and s.service_id is None and s.date is None
          and len(s.offered_slots) == 0 and s.selected_slot is None
          and s.user_id is not None and s.user_name is not None,
          f"provider={s.provider_id}, service={s.service_id}, date={s.date}, user={s.user_id}")

    appts = http_get("/appointments/")
    check("7b GET /appointments/ shows 1 row",
          len(appts) >= 1,
          f"rows={len(appts)}")


async def test_race_condition():
    print("\n--- Race condition ---")

    # State A: registers, checks availability, proposes slot 1
    sA = make_state()
    await call(register_user, name="user A", phone="5556667777", tool_call_id="tc21", state=sA)
    await call(check_availability, provider_id=1, date_text="tomorrow", tool_call_id="tc22", state=sA)
    await call(propose_booking, slot_number=1, tool_call_id="tc23", state=sA)

    # State B: registers, checks availability, proposes same slot 1
    sB = make_state()
    await call(register_user, name="user B", phone="6667778888", tool_call_id="tc24", state=sB)
    await call(check_availability, provider_id=1, date_text="tomorrow", tool_call_id="tc25", state=sB)
    await call(propose_booking, slot_number=1, tool_call_id="tc26", state=sB)

    # State A confirms first -> success
    result = await call(confirm_booking, tool_call_id="tc27", state=sA)
    ai_msg = get_ai_msg(result)
    check("8a state A confirms first -> success",
          sA.booking is not None,
          f"msg={ai_msg[:80]}")

    # State B confirms -> 409 message + fresh slots
    result = await call(confirm_booking, tool_call_id="tc28", state=sB)
    ai_msg = get_ai_msg(result)
    check("8b state B confirms after A -> slot taken message",
          "Sorry, that slot was just taken" in ai_msg,
          f"msg={ai_msg[:100]}")
    check("8b state B fresh slots, selected cleared",
          len(sB.offered_slots) > 0 and sB.selected_slot is None,
          f"slots={len(sB.offered_slots)}, selected={sB.selected_slot}")


async def main():
    subprocess.run(
        [sys.executable, "-m", "scripts.reset_and_seed", "--yes"],
        capture_output=True, check=True, cwd=".",
    )
    print("DB seeded.")

    await test_register_user()
    await test_check_availability()
    await test_propose_booking()
    await test_confirm_booking()
    await test_race_condition()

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
