"""
Compare the OLD and NEW "thinking off" flag for the NVIDIA Nemotron model.

Run it yourself (it makes LIVE model calls and uses your NVIDIA quota):

    .venv\\Scripts\\python scripts\\llm_thinking_check.py            # dry run: prints the plan only
    .venv\\Scripts\\python scripts\\llm_thinking_check.py --confirm  # 5 calls per mode, 10 in total

It builds the same ChatOpenAI client as the app (LLMClient, provider "nvidia",
the app's settings for key/model/temperature/max_tokens/timeout/base URL) and
sends one realistic voice-booking turn: the real voice system prompt, the
doctor list block, the app's tool definitions, and the caller saying
"Tomorrow." after choosing a doctor.

Modes:
  old  extra_body = {"chat_template_kwargs": {"thinking": False}}
  new  extra_body = {"chat_template_kwargs": {"enable_thinking": False}}

The request goes through ChatOpenAI's own payload builder and its OpenAI SDK
client, so the raw response is available: that is how this script can see a
reasoning field (reasoning_content / reasoning) that ChatOpenAI itself drops.

Printed per run: mode, seconds, completion tokens, reasoning tokens (if
reported), reasoning field present, tool call returned. Then the median
seconds per mode. Never printed: the API key, URLs, env values, or any
prompt / reply text. Errors print only their type and HTTP status.
"""
import argparse
import asyncio
import os
import statistics
import sys
import time
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RUNS_PER_MODE = 5
MODES = {
    "old": {"chat_template_kwargs": {"thinking": False}},
    "new": {"chat_template_kwargs": {"enable_thinking": False}},
}
DOCTORS = [
    # Same shape as the seeded clinic doctors; no database access.
    (1, "Dr. Priya Shah", "Physiotherapy", 1, "Physiotherapy Session"),
    (2, "Dr. Ravi Kumar", "Dentist", 2, "Dental Consultation"),
    (3, "Dr. Maya Singh", "Skin Specialist", 3, "Skin Consultation"),
]


def build_messages() -> list:
    """The voice prompt for a registered caller who chose the skin doctor."""
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

    from app.agents.state import BookingConversationState
    from app.prompts.booking import build_system_prompt
    from app.services.doctor_cache import DoctorCache, DoctorInfo

    state = BookingConversationState(
        channel="voice", user_id=1, user_name="Asha Rao", user_phone="9000000000", turn_count=4
    )
    doctors = [DoctorInfo(id=i, name=n, specialization=s, service_id=sid, service_name=sn)
               for i, n, s, sid, sn in DOCTORS]
    system = build_system_prompt(state, "voice") + "\n\n" + DoctorCache().get_system_prompt_block(doctors)
    system += "\n\nThe user chose provider_id=3 (Dr. Maya Singh, Skin Specialist)."
    return [
        SystemMessage(content=system),
        AIMessage(content="Great, you're all set, Asha! Which doctor would you like to see?"),
        HumanMessage(content="The skin doctor please."),
        AIMessage(content="Sure. Which day would you like?"),
        HumanMessage(content="Tomorrow."),
    ]


def build_chat_model(mode: str):
    """The app's NVIDIA ChatOpenAI client, with this mode's extra_body."""
    from app.services.llm.client import LLMClient

    app_client = LLMClient(provider="nvidia")
    model = app_client.client  # exactly what the app builds
    return app_client.model, model.model_copy(update={"extra_body": MODES[mode]})


def _reasoning_field_present(message: Any) -> bool:
    extra = getattr(message, "model_extra", None) or {}
    return any(extra.get(k) for k in ("reasoning_content", "reasoning"))


async def one_run(mode: str, messages: list) -> dict:
    from app.tools.booking_tools import TOOLS

    _, chat_model = build_chat_model(mode)
    bound = chat_model.bind_tools(TOOLS)
    payload = chat_model._get_request_payload(messages, **bound.kwargs)
    started = time.perf_counter()
    completion = await chat_model.async_client.create(**payload)
    seconds = time.perf_counter() - started

    usage = getattr(completion, "usage", None)
    details = getattr(usage, "completion_tokens_details", None) if usage else None
    message = completion.choices[0].message
    content = message.content or ""
    return {
        "mode": mode,
        "seconds": seconds,
        "completion_tokens": getattr(usage, "completion_tokens", None),
        "reasoning_tokens": getattr(details, "reasoning_tokens", None) if details else None,
        "reasoning_field": _reasoning_field_present(message) or "<think>" in content.lower(),
        "tool_call": bool(message.tool_calls),
    }


def _fmt(value: Any) -> str:
    return "n/a" if value is None else str(value)


async def run_all() -> int:
    messages = build_messages()
    seconds: dict[str, list[float]] = {m: [] for m in MODES}
    for i in range(RUNS_PER_MODE):
        for mode in MODES:  # interleaved so both modes see the same conditions
            try:
                r = await one_run(mode, messages)
            except Exception as exc:  # noqa: BLE001 - report type and status only
                status = getattr(exc, "status_code", None)
                print(f"run {i + 1} mode={mode} ERROR type={type(exc).__name__} status={_fmt(status)}")
                continue
            seconds[mode].append(r["seconds"])
            print(
                f"run {i + 1} mode={r['mode']} seconds={r['seconds']:.2f} "
                f"completion_tokens={_fmt(r['completion_tokens'])} "
                f"reasoning_tokens={_fmt(r['reasoning_tokens'])} "
                f"reasoning_field={'yes' if r['reasoning_field'] else 'no'} "
                f"tool_call={'yes' if r['tool_call'] else 'no'}"
            )
    print()
    for mode, values in seconds.items():
        median = f"{statistics.median(values):.2f}" if values else "n/a"
        print(f"median seconds mode={mode}: {median} ({len(values)} ok runs)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--confirm", action="store_true", help="actually make the live model calls")
    args = parser.parse_args()

    if not args.confirm:
        print("Dry run: no model calls made.")
        print(f"Would send {RUNS_PER_MODE} requests per mode ({RUNS_PER_MODE * len(MODES)} live calls in total),")
        print("interleaved old/new, using the app's NVIDIA settings and the real voice prompt + tools.")
        for mode, body in MODES.items():
            print(f"  mode={mode}: extra_body={body}")
        print("Re-run with --confirm to make the calls.")
        return 0
    return asyncio.run(run_all())


if __name__ == "__main__":
    sys.exit(main())
