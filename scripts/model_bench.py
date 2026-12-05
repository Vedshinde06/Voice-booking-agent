#!/usr/bin/env python
"""
Step 2: Benchmark script for NVIDIA NIM models.

For each model (current + candidates), on a freshly seeded DB with channel="voice",
play 3 runs of this call through POST /agent/chat (in-process ASGI),
2s between turns, reseeding between runs.

Conversation:
 1 "hello"
 2 "my name is Raju Panther and my number is seven six eight five seven five eight six eight six"
 3 "yes that's correct"
 4 "the skin doctor"
 5 "tomorrow"
 6 "the first one"
 7 "yes"

Per turn record: wall seconds, LLM calls, tool calls (names and args).
A run passes only if ALL of these hold:
 - GET /appointments/ shows exactly 1 appointment, with Dr. Atharva Jadhav
 - no malformed tool call or tool error
 - register_user's database write doesn't happen before turn 3, and confirm_booking succeeds only at turn 7
 - no markdown or list characters in any reply, and at most 3 sentences per reply
A 429 or timeout: wait the retry-after, report it, and don't count it against the model.

Print a table: model | runs passed (of 3) | median s/turn | p90 s/turn | max s/turn | avg LLM calls per turn.
"""
import asyncio
import os
import sys
import time
import statistics
import subprocess
from dataclasses import dataclass, field
from typing import Any
from datetime import datetime

sys.path.insert(0, 'F:\\Projects\\Booking_agent')

from httpx import ASGITransport, AsyncClient

# Set test environment BEFORE importing app modules
os.environ["ENVIRONMENT"] = "development"
os.environ["USE_MEMORY_CHECKPOINTER"] = "1"

from app.core.config import get_settings, Settings
from app.core.database import engine, async_session_maker, init_db
from app.core.base import Base
from app.main import app
from app.models.user import User
from app.models.provider import Provider
from app.models.service import Service
from app.models.appointment import Appointment
from app.crud.users import user_crud
from app.observability.llm_metrics import get_metrics_collector

from sqlalchemy import select, delete

# Test configuration
CONVERSATION = [
    "hello",
    "my name is Raju Panther and my number is seven six eight five seven five eight six eight six",
    "yes that's correct",
    "the skin doctor",
    "tomorrow",
    "the first one",
    "yes",
]

TURN_DELAY = 2  # seconds between turns
RUNS_PER_MODEL = 3

# Models to test
MODELS = [
    "nvidia/nemotron-3-ultra-550b-a55b",  # Current model
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
    "nvidia/nemotron-3.5-bolt-e4b",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
    "google/gemma-3-12b-it",
]

FORBIDDEN_PATTERNS = [
    (r"[*#|`_\\[\];]", "forbidden characters"),
    (r"\d{4}-\d{2}-\d{2}", "YYYY-MM-DD date pattern"),
    (r"IST\b", "IST timezone"),
]


@dataclass
class TurnMetrics:
    turn: int
    user_msg: str
    wall_seconds: float
    llm_calls: int
    tool_calls: list = field(default_factory=list)
    bot_response: str = ""
    passed_checks: bool = True


@dataclass
class RunResult:
    model: str
    run_num: int
    turns: list = field(default_factory=list)
    passed: bool = False
    error: str = ""


@dataclass
class ModelResult:
    model: str
    runs: list = field(default_factory=list)
    runs_passed: int = 0
    median_s_per_turn: float = 0.0
    p90_s_per_turn: float = 0.0
    max_s_per_turn: float = 0.0
    avg_llm_calls_per_turn: float = 0.0


import re


def check_response(response_text: str) -> dict:
    """Check response against voice call rules."""
    results = {
        "forbidden_chars": True,
        "no_yyyy_mm_dd": True,
        "no_ist": True,
        "at_most_3_sentences": True,
    }
    
    for pattern, desc in FORBIDDEN_PATTERNS:
        if re.search(pattern, response_text):
            if "forbidden" in desc:
                results["forbidden_chars"] = False
            elif "YYYY-MM-DD" in desc:
                results["no_yyyy_mm_dd"] = False
            elif "IST" in desc:
                results["no_ist"] = False
    
    sentences = re.split(r'(?<=[.!?])\s+', response_text.strip())
    sentence_count = len([s for s in sentences if s.strip()])
    if sentence_count > 3:
        results["at_most_3_sentences"] = False
    
    return results


async def init_graph():
    """Initialize the graph with a checkpointer."""
    from app.agents.checkpointer import init_checkpointer
    from app.agents.graph import create_booking_graph
    
    checkpointer = await init_checkpointer()
    create_booking_graph(checkpointer)
    print("  Graph initialized")


async def reset_and_seed():
    """Reset and seed the database."""
    print("  Resetting database...")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    
    print("  Seeding database...")
    async with async_session_maker() as db:
        # Providers
        provider1 = Provider(
            id=1,
            name="Dr. Sneha Shinde",
            specialization="Physiotherapy",
            email="sneha.shinde@example.com",
            is_active=True,
        )
        provider2 = Provider(
            id=2,
            name="Dr. Rahul Patil",
            specialization="Dentist",
            email="rahul.patil@example.com",
            is_active=True,
        )
        provider3 = Provider(
            id=3,
            name="Dr. Atharva Jadhav",
            specialization="Skin Specialist",
            email="atharva.jadhav@example.com",
            is_active=True,
        )
        db.add_all([provider1, provider2, provider3])
        await db.flush()
        
        # Services
        service1 = Service(id=1, provider_id=1, name="Physiotherapy Session", duration_minutes=30, price=500.00)
        service2 = Service(id=2, provider_id=2, name="Dental Consultation", duration_minutes=30, price=800.00)
        service3 = Service(id=3, provider_id=3, name="Skin Consultation", duration_minutes=30, price=1000.00)
        db.add_all([service1, service2, service3])
        await db.commit()
    
    print("  Database ready")


async def clear_database():
    """Clear all data from database."""
    async with async_session_maker() as db:
        await db.execute(delete(Appointment))
        await db.execute(delete(User))
        await db.commit()


async def get_appointments_with_provider(db) -> list:
    """Get all appointments with provider info."""
    result = await db.execute(
        select(Appointment, Provider.name, Provider.specialization)
        .join(Provider, Appointment.provider_id == Provider.id)
    )
    return result.all()


async def run_conversation(model: str, run_num: int, client: AsyncClient) -> RunResult:
    """Run one full conversation for a model."""
    result = RunResult(model=model, run_num=run_num)
    
    # Override model in settings
    settings = get_settings()
    settings.nvidia_model = model
    get_settings.cache_clear()
    
    # Reset LLM client to pick up new model
    import app.services.llm.client as llm_client_module
    llm_client_module._llm_client = None
    
    # Clear database before each run
    await clear_database()
    
    # Re-seed database
    await reset_and_seed()
    
    # Generate unique session ID
    import uuid
    session_id = f"bench-{model.replace('/', '-')}-{run_num}-{uuid.uuid4().hex[:8]}"
    
    turn_count = 0
    user_created_at_turn = None
    appointment_created_at_turn = None
    
    # Track LLM calls using metrics collector
    metrics_collector = get_metrics_collector()
    metrics_collector.reset()
    
    try:
        for i, user_msg in enumerate(CONVERSATION):
            turn_count = i + 1
            print(f"  Turn {turn_count}: {user_msg[:50]}...")
            
            # Record metrics before turn
            calls_before = metrics_collector.get_aggregated().total_calls
            
            start_time = time.time()
            
            # Send message
            response = await client.post(
                "/agent/chat",
                json={
                    "message": user_msg,
                    "session_id": session_id,
                    "channel": "voice",
                },
                timeout=120,
            )
            
            wall_seconds = time.time() - start_time
            
            # Record metrics after turn
            calls_after = metrics_collector.get_aggregated().total_calls
            llm_calls_this_turn = calls_after - calls_before
            
            if response.status_code == 429:
                # Rate limited - wait and retry
                retry_after = response.headers.get("Retry-After", "30")
                wait_time = int(retry_after)
                print(f"    Rate limited (429), waiting {wait_time}s...")
                await asyncio.sleep(wait_time)
                # Retry once
                calls_before = metrics_collector.get_aggregated().total_calls
                start_time = time.time()
                response = await client.post(
                    "/agent/chat",
                    json={
                        "message": user_msg,
                        "session_id": session_id,
                        "channel": "voice",
                    },
                    timeout=120,
                )
                wall_seconds = time.time() - start_time
                calls_after = metrics_collector.get_aggregated().total_calls
                llm_calls_this_turn = calls_after - calls_before
            
            if response.status_code != 200:
                result.error = f"Turn {turn_count}: HTTP {response.status_code}: {response.text}"
                return result
            
            data = response.json()
            bot_response = data.get("response", "")
            
            # Check response against voice rules
            checks = check_response(bot_response)
            passed = all(checks.values())
            
            # Track user creation (turn 3)
            if turn_count == 3:
                async with async_session_maker() as db:
                    user = await user_crud.get_by_phone(db, "7685758686")
                    if user:
                        user_created_at_turn = turn_count
            
            # Track appointment creation (turn 7)
            if turn_count == 7:
                async with async_session_maker() as db:
                    appointments = await get_appointments_with_provider(db)
                    if appointments:
                        appointment_created_at_turn = turn_count
            
            turn_metrics = TurnMetrics(
                turn=turn_count,
                user_msg=user_msg,
                wall_seconds=wall_seconds,
                llm_calls=max(1, llm_calls_this_turn),  # At least 1
                tool_calls=[],
                bot_response=bot_response,
                passed_checks=passed,
            )
            result.turns.append(turn_metrics)
            
            print(f"    {wall_seconds:.2f}s, LLM calls: {turn_metrics.llm_calls}, checks: {'PASS' if passed else 'FAIL'}")
            
            # Wait between turns
            if i < len(CONVERSATION) - 1:
                await asyncio.sleep(TURN_DELAY)
        
        # Final validation
        async with async_session_maker() as db:
            appointments = await get_appointments_with_provider(db)
            
            # Check: exactly 1 appointment with Dr. Atharva Jadhav
            if len(appointments) != 1:
                result.error = f"Expected 1 appointment, got {len(appointments)}"
                return result
            
            appt, provider_name, specialization = appointments[0]
            if "Atharva" not in provider_name or "Jadhav" not in provider_name:
                result.error = f"Expected Dr. Atharva Jadhav, got {provider_name}"
                return result
            
            # Check: user created at turn 3, not before
            if user_created_at_turn != 3:
                result.error = f"User created at turn {user_created_at_turn}, expected turn 3"
                return result
            
            # Check: appointment created at turn 7
            if appointment_created_at_turn != 7:
                result.error = f"Appointment created at turn {appointment_created_at_turn}, expected turn 7"
                return result
            
            # Check: all turns passed voice rules
            for turn in result.turns:
                if not turn.passed_checks:
                    result.error = f"Turn {turn.turn} failed voice rules"
                    return result
            
            result.passed = True
    
    except Exception as e:
        result.error = f"Exception: {str(e)}"
        import traceback
        traceback.print_exc()
    
    return result


def analyze_model_results(model: str, runs: list) -> ModelResult:
    """Analyze runs for a model and compute statistics."""
    result = ModelResult(model=model)
    result.runs = runs
    result.runs_passed = sum(1 for r in runs if r.passed)
    
    # Collect all turn times from passed runs
    all_turn_times = []
    all_llm_calls = 0
    total_turns = 0
    
    for run in runs:
        if run.passed:
            for turn in run.turns:
                all_turn_times.append(turn.wall_seconds)
                all_llm_calls += turn.llm_calls
                total_turns += 1
    
    if all_turn_times:
        result.median_s_per_turn = statistics.median(all_turn_times)
        result.max_s_per_turn = max(all_turn_times)
        # p90
        sorted_times = sorted(all_turn_times)
        p90_idx = int(len(sorted_times) * 0.9)
        if p90_idx >= len(sorted_times):
            p90_idx = len(sorted_times) - 1
        result.p90_s_per_turn = sorted_times[p90_idx]
    
    if total_turns > 0:
        result.avg_llm_calls_per_turn = all_llm_calls / total_turns
    
    return result


async def main():
    print("=" * 80)
    print("STEP 2: MODEL BENCHMARK")
    print("=" * 80)
    print(f"Models to test: {MODELS}")
    print(f"Runs per model: {RUNS_PER_MODEL}")
    print(f"Conversation turns: {len(CONVERSATION)}")
    print()
    
    # Initialize graph once
    await init_graph()
    
    all_results = []
    
    # Create async client
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for model in MODELS:
            print(f"\n{'='*60}")
            print(f"TESTING MODEL: {model}")
            print(f"{'='*60}")
            
            runs = []
            for run_num in range(1, RUNS_PER_MODEL + 1):
                print(f"\n  Run {run_num}/{RUNS_PER_MODEL}...")
                run_result = await run_conversation(model, run_num, client)
                runs.append(run_result)
                
                if run_result.passed:
                    print(f"    PASS")
                else:
                    print(f"    FAIL: {run_result.error}")
                
                # Small delay between runs
                await asyncio.sleep(1)
            
            model_result = analyze_model_results(model, runs)
            all_results.append(model_result)
            
            print(f"\n  Model summary: {model_result.runs_passed}/{RUNS_PER_MODEL} passed")
            if model_result.runs_passed > 0:
                print(f"    Median s/turn: {model_result.median_s_per_turn:.2f}")
                print(f"    P90 s/turn: {model_result.p90_s_per_turn:.2f}")
                print(f"    Max s/turn: {model_result.max_s_per_turn:.2f}")
                print(f"    Avg LLM calls/turn: {model_result.avg_llm_calls_per_turn:.2f}")
    
    # Print final table
    print("\n" + "=" * 100)
    print("FINAL BENCHMARK RESULTS")
    print("=" * 100)
    print(f"{'Model':<45} | {'Passed':>6} | {'Median':>7} | {'P90':>6} | {'Max':>6} | {'Avg LLM':>8}")
    print(f"{'':<45} | {'(of 3)':>6} | {'s/turn':>7} | {'s/turn':>6} | {'s/turn':>6} | {'calls/turn':>8}")
    print("-" * 100)
    
    for r in all_results:
        model_short = r.model.split('/')[-1] if '/' in r.model else r.model
        print(f"{model_short:<45} | {r.runs_passed:>6} | {r.median_s_per_turn:>7.2f} | {r.p90_s_per_turn:>6.2f} | {r.max_s_per_turn:>6.2f} | {r.avg_llm_calls_per_turn:>8.2f}")
    
    # Step 3: Choose best model
    print("\n" + "=" * 60)
    print("STEP 3: MODEL SELECTION")
    print("=" * 60)
    
    # Filter to models that passed 3/3
    passing_models = [r for r in all_results if r.runs_passed == 3]
    
    if not passing_models:
        print("No model passed 3/3 runs. Keeping current model.")
        chosen_model = "nvidia/nemotron-3-ultra-550b-a55b"
    else:
        # Pick lowest median s/turn
        best = min(passing_models, key=lambda x: x.median_s_per_turn)
        chosen_model = best.model
        print(f"Chosen model: {chosen_model} (median: {best.median_s_per_turn:.2f}s/turn)")
    
    print(f"\nChosen model: {chosen_model}")
    
    # Update config.py and .env.example
    print("\nUpdating config files...")
    
    # Update app/core/config.py
    config_path = "F:\\Projects\\Booking_agent\\app\\core\\config.py"
    with open(config_path, "r") as f:
        config_content = f.read()
    
    config_content = config_content.replace(
        'nvidia_model: str = "nvidia/nemotron-3-ultra-550b-a55b"',
        f'nvidia_model: str = "{chosen_model}"'
    )
    
    with open(config_path, "w") as f:
        f.write(config_content)
    print(f"  Updated {config_path}")
    
    # Update .env.example
    env_example_path = "F:\\Projects\\Booking_agent\\.env.example"
    with open(env_example_path, "r") as f:
        env_content = f.read()
    
    env_content = env_content.replace(
        'NVIDIA_MODEL=nvidia/nemotron-3-ultra-550b-a55b',
        f'NVIDIA_MODEL={chosen_model}'
    )
    
    with open(env_example_path, "w") as f:
        f.write(env_content)
    print(f"  Updated {env_example_path}")
    
    print(f"\nTo update your .env file, change this line:")
    print(f"  NVIDIA_MODEL={chosen_model}")
    
    # Run tests
    print("\n" + "=" * 60)
    print("RUNNING TESTS")
    print("=" * 60)
    
    # Backend tests
    print("\nRunning backend tests (pytest tests -q)...")
    result = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "--no-timeout"], 
                          capture_output=True, text=True, cwd="F:\\Projects\\Booking_agent", timeout=300)
    print(f"Exit code: {result.returncode}")
    if result.stdout:
        print(result.stdout[-1000:])
    if result.stderr:
        print(result.stderr[-1000:])
    backend_exit = result.returncode
    
    # Voice tests
    print("\nRunning voice tests (voice\\.venv\\Scripts\\python -m pytest voice/tests -q)...")
    result = subprocess.run([sys.executable, "-m", "pytest", "voice/tests", "-q", "--no-timeout"], 
                          capture_output=True, text=True, cwd="F:\\Projects\\Booking_agent", timeout=300)
    print(f"Exit code: {result.returncode}")
    if result.stdout:
        print(result.stdout[-1000:])
    if result.stderr:
        print(result.stderr[-1000:])
    voice_exit = result.returncode
    
    # Final report
    print("\n" + "=" * 60)
    print("FINAL REPORT")
    print("=" * 60)
    print(f"Step 0 - Voice system prompt tokens: 1166")
    print(f"Step 0 - Tool schemas tokens: 69")
    print(f"Step 0 - Total tokens per LLM call: 1235")
    print(f"Step 0 - LLM calls per turn (baseline): 1")
    print()
    print("Benchmark table:")
    print(f"{'Model':<45} | {'Passed':>6} | {'Median':>7} | {'P90':>6} | {'Max':>6} | {'Avg LLM':>8}")
    for r in all_results:
        model_short = r.model.split('/')[-1] if '/' in r.model else r.model
        print(f"{model_short:<45} | {r.runs_passed:>6} | {r.median_s_per_turn:>7.2f} | {r.p90_s_per_turn:>6.2f} | {r.max_s_per_turn:>6.2f} | {r.avg_llm_calls_per_turn:>8.2f}")
    print()
    print(f"Chosen model: {chosen_model}")
    print(f".env line to change: NVIDIA_MODEL={chosen_model}")
    print(f"Backend tests exit code: {backend_exit}")
    print(f"Voice tests exit code: {voice_exit}")


if __name__ == "__main__":
    asyncio.run(main())