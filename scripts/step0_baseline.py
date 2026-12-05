#!/usr/bin/env python
"""
Step 0: Baseline measurement - token size estimation and LLM call counting.
"""
import asyncio
import os
import sys
sys.path.insert(0, 'F:\\Projects\\Booking_agent')

from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.messages import SystemMessage, HumanMessage
from langchain_openai import ChatOpenAI

from app.prompts.booking import build_system_prompt, VOICE_CALL_RULES
from app.tools.booking_tools import TOOLS
from app.agents.state import BookingConversationState


def estimate_tokens(text: str) -> int:
    """Estimate tokens using characters / 4."""
    return len(text) // 4


def get_tool_schemas_text() -> str:
    """Get the JSON schema representation of all tools that gets sent to LLM."""
    schemas = []
    for tool in TOOLS:
        # Get the tool's schema
        schema = tool.get_input_schema()
        schemas.append(str(schema))
    return "\n".join(schemas)


async def main():
    # Build a sample state for voice channel
    IST = ZoneInfo("Asia/Kolkata")
    now = datetime.now(IST)
    today_str = now.strftime("%A, %B %d, %Y")
    
    state = BookingConversationState(
        channel="voice",
        user_id=None,
        user_name=None,
        user_phone=None,
        provider_id=None,
        service_id=None,
        date=None,
        offered_slots=[],
        selected_slot=None,
        booking=None,
        messages=[],
        turn_count=0,
        last_user_message="",
    )
    
    # Build the voice system prompt
    system_prompt = build_system_prompt(state, channel="voice")
    
    print("=" * 60)
    print("STEP 0: BASELINE MEASUREMENT")
    print("=" * 60)
    
    # (a) Voice system prompt token size
    prompt_tokens = estimate_tokens(system_prompt)
    prompt_chars = len(system_prompt)
    print(f"\n(a) Voice System Prompt:")
    print(f"    Characters: {prompt_chars}")
    print(f"    Estimated tokens (chars/4): {prompt_tokens}")
    
    # Show the prompt preview
    print(f"\n    Prompt preview (first 500 chars):")
    print(f"    {system_prompt[:500]}...")
    
    # (b) Tool schemas token size
    tool_schemas_text = get_tool_schemas_text()
    tool_tokens = estimate_tokens(tool_schemas_text)
    tool_chars = len(tool_schemas_text)
    print(f"\n(b) Tool Schemas (all 5 tools):")
    print(f"    Characters: {tool_chars}")
    print(f"    Estimated tokens (chars/4): {tool_tokens}")
    
    print(f"\n    Tool schemas preview:")
    print(f"    {tool_schemas_text[:500]}...")
    
    # Total tokens per LLM call (prompt + tools)
    total_tokens = prompt_tokens + tool_tokens
    print(f"\n(c) Total estimated tokens per LLM call (prompt + tools): {total_tokens}")
    
    # Test LLM call counting by running one voice conversation turn
    print("\n" + "=" * 60)
    print("LLM CALL COUNTING TEST")
    print("=" * 60)
    
    # Check if we have API key
    from app.core.config import get_settings
    settings = get_settings()
    api_key = settings.nvidia_api_key
    if not api_key:
        print("NVIDIA_API_KEY not set, skipping actual LLM calls")
        return
    
    # Create a minimal LLM client to test
    from app.services.llm.client import LLMClient
    
    client = LLMClient()
    
    # Add a counter to track LLM calls
    original_ainvoke_with_tools = client.ainvoke_with_tools
    call_count = 0
    
    async def counting_ainvoke_with_tools(messages, operation="chat_with_tools"):
        nonlocal call_count
        call_count += 1
        print(f"  LLM Call #{call_count}: operation={operation}")
        return await original_ainvoke_with_tools(messages, operation)
    
    client.ainvoke_with_tools = counting_ainvoke_with_tools
    
    # Run a test turn
    test_state = BookingConversationState(
        channel="voice",
        user_id=1,
        user_name="Raju Panther",
        user_phone="7685758686",
        provider_id=None,
        service_id=None,
        date=None,
        offered_slots=[],
        selected_slot=None,
        booking=None,
        messages=[HumanMessage(content="hello")],
        turn_count=1,
        last_user_message="hello",
    )
    
    messages = [SystemMessage(content=build_system_prompt(test_state, channel="voice"))]
    messages.append(HumanMessage(content="hello"))
    
    print("\nRunning test turn with 'hello'...")
    try:
        response = await client.ainvoke_with_tools(messages)
        print(f"Response type: {type(response).__name__}")
        if hasattr(response, 'tool_calls') and response.tool_calls:
            print(f"Tool calls: {response.tool_calls}")
        print(f"Total LLM calls for this turn: {call_count}")
    except Exception as e:
        print(f"Error: {e}")


if __name__ == "__main__":
    asyncio.run(main())