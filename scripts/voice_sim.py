#!/usr/bin/env python
"""
Voice dry-run script.

Simulates a voice call by sending messages to /agent/chat with channel="voice"
and validates the responses against voice call rules.

Test flow:
1. "hello" -> greeting
2. "my name is ... and my number is ..." -> READBACK_REQUIRED, no user row yet
3. "yes that's correct" -> doctors listed, user created
4. "the skin doctor" -> date asked
5. "tomorrow" -> slots offered
6. "the first one" -> recap with "Shall I book it?"
7. "same time" -> ERROR (no affirmation), 0 appointments, agent asks again
8. "yes" -> exactly 1 appointment created
"""
import sys
import time
import re
import requests

BASE_URL = "http://127.0.0.1:8000"

# Test conversation script - updated for new consent flow
CONVERSATION = [
    "hello",
    "my name is Raju Panther and my number is seven six eight five seven five eight six eight six",
    "yes that's correct",
    "the skin doctor",
    "tomorrow",
    "the first one",
    "same time",  # Should fail - no affirmation
    "yes",  # Should succeed
]

FORBIDDEN_PATTERNS = [
    (r"[*#|`_\\[\];]", "forbidden characters (* # | ` _ [ ] ;)"),
    (r"\d{4}-\d{2}-\d{2}", "YYYY-MM-DD date pattern"),
    (r"IST\b", "IST timezone"),
]


def check_response(response_text: str, turn: int) -> dict:
    """Check response against voice call rules."""
    results = {
        "forbidden_chars": True,
        "no_yyyy_mm_dd": True,
        "no_ist": True,
        "at_most_3_sentences": True,
    }
    
    # Check forbidden characters
    for pattern, desc in FORBIDDEN_PATTERNS:
        if re.search(pattern, response_text):
            if "forbidden characters" in desc:
                results["forbidden_chars"] = False
            elif "YYYY-MM-DD" in desc:
                results["no_yyyy_mm_dd"] = False
            elif "IST" in desc:
                results["no_ist"] = False
    
    # Check sentence count (at most 3 sentences)
    sentences = re.split(r'(?<=[.!?])\s+', response_text.strip())
    sentence_count = len([s for s in sentences if s.strip()])
    if sentence_count > 3:
        results["at_most_3_sentences"] = False
    
    return results


def print_results(turn: int, user_msg: str, bot_response: str, checks: dict):
    """Print the turn results."""
    print(f"\n{'='*60}")
    print(f"TURN {turn}")
    print(f"{'='*60}")
    print(f"USER: {user_msg}")
    print(f"BOT:  {bot_response}")
    print("\nVALIDATION:")
    for check, passed in checks.items():
        status = "PASS" if passed else "FAIL"
        print(f"  {check}: {status}")
    
    all_pass = all(checks.values())
    print(f"\nOVERALL: {'PASS' if all_pass else 'FAIL'}")
    return all_pass


def check_user_count():
    """Check how many users exist via the users endpoint."""
    try:
        response = requests.get(f"{BASE_URL}/users/")
        if response.status_code == 200:
            users = response.json()
            return len(users)
    except Exception:
        pass
    return -1


def check_appointment_count():
    """Check how many appointments exist."""
    try:
        response = requests.get(f"{BASE_URL}/appointments/")
        if response.status_code == 200:
            appointments = response.json()
            return len(appointments)
    except Exception:
        pass
    return -1


def main():
    # Create a fresh session
    import uuid
    session_id = f"voice-test-{uuid.uuid4().hex[:12]}"
    
    all_passed = True
    turn_results = []
    
    # Initial checks
    initial_users = check_user_count()
    initial_appointments = check_appointment_count()
    print(f"INITIAL STATE: users={initial_users}, appointments={initial_appointments}")
    
    for i, user_msg in enumerate(CONVERSATION):
        turn_num = i + 1
        print(f"\n{'='*60}")
        print(f"TURN {turn_num}: Sending '{user_msg}'")
        print(f"{'='*60}")
        
        # Send message
        response = requests.post(
            f"{BASE_URL}/agent/chat",
            json={
                "message": user_msg,
                "session_id": session_id,
                "channel": "voice",
            },
            timeout=60,
        )
        
        if response.status_code != 200:
            print(f"ERROR: HTTP {response.status_code}: {response.text}")
            all_passed = False
            turn_results.append({
                "turn": turn_num,
                "user_msg": user_msg,
                "bot_response": f"HTTP {response.status_code}",
                "passed": False,
            })
            continue
        
        data = response.json()
        bot_response = data.get("response", "")
        
        # Print bot response
        print(f"BOT: {bot_response}")
        
        # Check response against voice rules
        checks = check_response(bot_response, turn_num)
        passed = all(checks.values())
        for check, check_passed in checks.items():
            status = "PASS" if check_passed else "FAIL"
            print(f"  {check}: {status}")
        
        # Turn-specific assertions
        turn_passed = True
        
        if turn_num == 2:
            # After name/phone - should be READBACK_REQUIRED, no user created yet
            if "READBACK_REQUIRED" not in bot_response:
                print("ASSERTION FAIL: Expected READBACK_REQUIRED in turn 2")
                turn_passed = False
            users_after = check_user_count()
            if users_after != initial_users:
                print(f"ASSERTION FAIL: Expected {initial_users} users, got {users_after}")
                turn_passed = False
            else:
                print(f"ASSERTION PASS: No user created yet (users={users_after})")
        
        elif turn_num == 3:
            # After "yes that's correct" - doctors should be listed, user created
            users_after = check_user_count()
            if users_after != initial_users + 1:
                print(f"ASSERTION FAIL: Expected {initial_users + 1} users, got {users_after}")
                turn_passed = False
            else:
                print(f"ASSERTION PASS: User created (users={users_after})")
            # Should mention doctors
            if "doctor" not in bot_response.lower() and "dr." not in bot_response.lower():
                print("ASSERTION FAIL: Expected doctors to be listed")
                turn_passed = False
            else:
                print("ASSERTION PASS: Doctors listed")
        
        elif turn_num == 7:
            # After "same time" - should be ERROR (no affirmation), 0 appointments
            if "Shall I book it?" not in bot_response and "not clearly said yes" not in bot_response:
                print("ASSERTION FAIL: Expected agent to ask for confirmation again")
                turn_passed = False
            else:
                print("ASSERTION PASS: Agent asked for confirmation again")
            appointments_after = check_appointment_count()
            if appointments_after != initial_appointments:
                print(f"ASSERTION FAIL: Expected {initial_appointments} appointments, got {appointments_after}")
                turn_passed = False
            else:
                print(f"ASSERTION PASS: No appointment created (appointments={appointments_after})")
        
        elif turn_num == 8:
            # After "yes" - should have exactly 1 appointment
            appointments_after = check_appointment_count()
            if appointments_after != initial_appointments + 1:
                print(f"ASSERTION FAIL: Expected {initial_appointments + 1} appointments, got {appointments_after}")
                turn_passed = False
            else:
                print(f"ASSERTION PASS: Appointment created (appointments={appointments_after})")
        
        overall_passed = passed and turn_passed
        print(f"TURN RESULT: {'PASS' if overall_passed else 'FAIL'}")
        
        turn_results.append({
            "turn": turn_num,
            "user_msg": user_msg,
            "bot_response": bot_response,
            "checks": checks,
            "passed": overall_passed,
        })
        all_passed = all_passed and overall_passed
        
        # Wait between turns
        if i < len(CONVERSATION) - 1:
            time.sleep(2)
    
    # Final summary
    print(f"\n{'='*60}")
    print("FULL TRANSCRIPT")
    print(f"{'='*60}")
    for tr in turn_results:
        print(f"\nTURN {tr['turn']}")
        print(f"USER: {tr['user_msg']}")
        print(f"BOT:  {tr['bot_response']}")
    
    print(f"\n{'='*60}")
    print(f"FINAL RESULT: {'ALL TESTS PASSED' if all_passed else 'SOME TESTS FAILED'}")
    print(f"{'='*60}")
    
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())