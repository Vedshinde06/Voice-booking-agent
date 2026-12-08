import asyncio
import sys
sys.path.insert(0, 'F:\\Projects\\Booking_agent')

from app.services.doctor_cache import DoctorCache
from app.agents.state import BookingConversationState
from app.agents.graph import _build_messages
from langchain_core.messages import HumanMessage

async def test():
    # Test the doctor cache
    cache = DoctorCache()
    doctors = await cache.get_doctors()
    print(f"Doctors from cache: {len(doctors)}")
    for d in doctors:
        print(f"  {d.id}. {d.name}, {d.specialization}, service: {d.service_name}")
    
    block = cache.get_system_prompt_block()
    print(f"\nDoctor block length: {len(block)}")
    print(f"Doctor block preview: {block[:200]}...")
    
    # Test building messages
    cache = DoctorCache()
    doctor_block = cache.get_system_prompt_block()
    state = BookingConversationState(
        channel="text",
        messages=[],
        doctor_block=doctor_block
    )
    
    # Add a human message
    from langchain_core.messages import HumanMessage
    state.messages = [HumanMessage(content="Sisi Kumar, 4569856985")]
    
    messages = _build_messages(state)
    print(f"\nSystem prompt length: {len(messages[0].content)}")
    print(f"System prompt preview:\n{messages[0].content[:500]}...")

asyncio.run(test())