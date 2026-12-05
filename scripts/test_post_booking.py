"""
Test post-booking scenario: book an appointment, then send follow-up messages.
This simulates the user's described failing turns: "can i change the slot time", "ok", "?", "bro", "yoo"
"""
import asyncio
import sys
import subprocess

sys.path.insert(0, ".")

from app.agents.checkpointer import init_checkpointer
from app.agents.graph import create_booking_graph
from app.agents.booking_agent import booking_agent


async def chat_turn(session, message):
    """Send one message to the agent and return the response dict."""
    result = await booking_agent.chat(
        message=message,
        session_id=session,
    )
    return result


async def test_post_booking():
    print("\n=========== TEST: Post-booking scenario ============")
    session = f"post_booking_{int(__import__('time').time())}"
    
    # Complete a booking first
    turns = [
        "My name is Post User, 9998887777",
        "1",  # provider
        "tomorrow",  # date
        "slot 1",  # select slot
        "yes",  # confirm
    ]
    
    for i, msg in enumerate(turns):
        print(f"\n--- Turn {i+1}: USER: {msg} ---")
        result = await chat_turn(session, msg)
        resp = result.get("response", "")
        step = result.get("step", "")
        print(f"AGENT: {resp[:200]}")
        print(f"  (step={step})")
        await asyncio.sleep(2)
    
    # Verify booking was created
    booking = result.get("booking")
    print(f"\nBooking created: {booking is not None}")
    if booking:
        print(f"Appointment ID: {booking.get('appointment_id')}")
    
    await asyncio.sleep(2)
    
    # Now send the problematic follow-up messages
    followup_messages = [
        "can i change the slot time",
        "ok",
        "?",
        "bro",
        "yoo",
    ]
    
    for i, msg in enumerate(followup_messages):
        print(f"\n--- Follow-up {i+1}: USER: {msg} ---")
        result = await chat_turn(session, msg)
        resp = result.get("response", "")
        step = result.get("step", "")
        print(f"AGENT: {resp[:200]}")
        print(f"  (step={step})")
        # Check if we got the "Sorry..." message
        if "sorry" in resp.lower() and "went wrong" in resp.lower():
            print(f"  *** GOT 'SORRY' MESSAGE ***")
        await asyncio.sleep(2)
    
    print("\n=========== TEST COMPLETE ============")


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

    await test_post_booking()


if __name__ == "__main__":
    asyncio.run(main())