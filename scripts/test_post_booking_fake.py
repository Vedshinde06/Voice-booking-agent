"""
Test post-booking scenario using a FAKE LLM that returns scripted AIMessages.
This avoids hitting Groq rate limits.
"""
import asyncio
import sys
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, ".")

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import BaseTool

from app.agents.checkpointer import init_checkpointer
from app.agents.graph import create_booking_graph
from app.agents.booking_agent import booking_agent
from app.agents.state import BookingConversationState


# Fake LLM that returns scripted responses based on the conversation state
class FakeLLM:
    """Fake LLM that returns predefined responses for testing."""
    
    def __init__(self):
        self.call_count = 0
        self.responses = []
        self.tools = {}
    
    def bind_tools(self, tools):
        """Mock bind_tools to return self with tools stored."""
        self.tools = {t.name: t for t in tools}
        return self
    
    async def ainvoke_with_tools(self, messages, operation="chat_with_tools"):
        """Return scripted response based on message history."""
        return await self.ainvoke(messages)
    
    async def ainvoke(self, messages):
        """Return scripted response based on message history."""
        self.call_count += 1
        print(f"  [FakeLLM] Call #{self.call_count}, messages={len(messages)}")
        
        # Get the last human message
        last_human = None
        for msg in reversed(messages):
            if isinstance(msg, HumanMessage):
                last_human = msg.content
                break
        
        # Get the last AI message with tool calls
        last_ai_with_tools = None
        for msg in reversed(messages):
            if isinstance(msg, AIMessage) and getattr(msg, "tool_calls", None):
                last_ai_with_tools = msg
                break
        
        # Check if there are ToolMessages after the last AI tool call
        has_tool_results = False
        if last_ai_with_tools:
            for msg in messages[messages.index(last_ai_with_tools)+1:]:
                if isinstance(msg, ToolMessage):
                    has_tool_results = True
                    break
        
        print(f"  [FakeLLM] Last human: {last_human}")
        print(f"  [FakeLLM] Has tool results: {has_tool_results}")
        
        # Scripted responses for the post-booking scenario
        if self.call_count == 1:
            # First turn: user gives name and phone -> register_user tool call
            return AIMessage(
                content="",
                tool_calls=[{
                    "name": "register_user",
                    "args": {"name": "Post User", "phone": "9998887777"},
                    "id": "call_1"
                }]
            )
        elif self.call_count == 2:
            # After register_user -> list providers
            return AIMessage(
                content="",
                tool_calls=[{
                    "name": "list_providers",
                    "args": {},
                    "id": "call_2"
                }]
            )
        elif self.call_count == 3:
            # After list_providers -> user says "1" (provider) -> list services
            return AIMessage(
                content="",
                tool_calls=[{
                    "name": "list_services",
                    "args": {"provider_id": 1},
                    "id": "call_3"
                }]
            )
        elif self.call_count == 4:
            # After list_services -> user says "tomorrow" -> check_availability
            return AIMessage(
                content="",
                tool_calls=[{
                    "name": "check_availability",
                    "args": {"provider_id": 1, "service_id": 1, "date": "2026-12-03"},
                    "id": "call_4"
                }]
            )
        elif self.call_count == 5:
            # After check_availability -> user says "slot 1" -> book_appointment
            return AIMessage(
                content="",
                tool_calls=[{
                    "name": "book_appointment",
                    "args": {"provider_id": 1, "service_id": 1, "slot_index": 0},
                    "id": "call_5"
                }]
            )
        elif self.call_count == 6:
            # After book_appointment -> user says "yes" -> confirm booking
            return AIMessage(
                content="Great! Your appointment is confirmed. Appointment ID: 123",
                tool_calls=[]
            )
        elif self.call_count == 7:
            # Follow-up 1: "can i change the slot time" -> explain how to change
            return AIMessage(
                content="To change your appointment time, you'll need to cancel the current booking and create a new one. Would you like me to help you with that?",
                tool_calls=[]
            )
        elif self.call_count == 8:
            # Follow-up 2: "ok" -> ask for new preferences
            return AIMessage(
                content="Sure! What date and time would you prefer for the new appointment?",
                tool_calls=[]
            )
        elif self.call_count == 9:
            # Follow-up 3: "?" -> clarify
            return AIMessage(
                content="I'm here to help! Please let me know what date and time you'd like for your new appointment.",
                tool_calls=[]
            )
        elif self.call_count == 10:
            # Follow-up 4: "bro" -> friendly response
            return AIMessage(
                content="Hey! How can I help you with your appointment today?",
                tool_calls=[]
            )
        elif self.call_count == 11:
            # Follow-up 5: "yoo" -> friendly response
            return AIMessage(
                content="Hello! What can I do for you?",
                tool_calls=[]
            )
        else:
            # Default response
            return AIMessage(
                content="I'm here to help with your booking. What would you like to do?",
                tool_calls=[]
            )


async def test_post_booking_fake():
    print("\n=========== TEST: Post-booking scenario (FAKE LLM) ============")
    session = f"post_booking_fake_{int(__import__('time').time())}"
    
    # Create fake LLM
    fake_llm = FakeLLM()
    
    # Patch the get_llm_client function in the llm client module
    import app.services.llm.client as llm_client_module
    
    def mock_get_llm_client():
        mock_client = MagicMock()
        mock_client.ainvoke_with_tools = fake_llm.ainvoke_with_tools
        return mock_client
    
    original_get_llm_client = llm_client_module.get_llm_client
    llm_client_module.get_llm_client = mock_get_llm_client
    
    try:
        # Initialize the graph
        cp = await init_checkpointer()
        create_booking_graph(cp)
        
        # Run the post-booking scenario
        turns = [
            "My name is Post User, 9998887777",
            "1",
            "tomorrow",
            "slot 1",
            "yes",
        ]
        
        for i, msg in enumerate(turns):
            print(f"\n--- Turn {i+1}: USER: {msg} ---")
            result = await booking_agent.chat(
                message=msg,
                session_id=session,
            )
            resp = result.get("response", "")
            step = result.get("step", "")
            print(f"AGENT: {resp[:200]}")
            print(f"  (step={step})")
            
            # Check for "Sorry..." message
            if "sorry" in resp.lower() and "went wrong" in resp.lower():
                print(f"  *** GOT 'SORRY' MESSAGE ***")
        
        # Verify booking was created
        booking = result.get("booking")
        print(f"\nBooking created: {booking is not None}")
        if booking:
            print(f"Appointment ID: {booking.get('appointment_id')}")
        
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
            result = await booking_agent.chat(
                message=msg,
                session_id=session,
            )
            resp = result.get("response", "")
            step = result.get("step", "")
            print(f"AGENT: {resp[:200]}")
            print(f"  (step={step})")
            
            # Check if we got the "Sorry..." message
            if "sorry" in resp.lower() and "went wrong" in resp.lower():
                print(f"  *** GOT 'SORRY' MESSAGE ***")
        
        print("\n=========== TEST COMPLETE ============")
        
    finally:
        # Restore original
        llm_client_module.get_llm_client = original_get_llm_client


async def main():
    await test_post_booking_fake()


if __name__ == "__main__":
    asyncio.run(main())