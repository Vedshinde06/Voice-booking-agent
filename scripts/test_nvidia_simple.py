"""Simple test to verify NVIDIA LLM integration works."""
import asyncio
import sys
sys.path.insert(0, ".")

from app.agents.checkpointer import init_checkpointer
from app.agents.graph import create_booking_graph
from app.agents.booking_agent import booking_agent


async def test():
    cp = await init_checkpointer()
    create_booking_graph(cp)
    
    session = f"test_simple_{int(asyncio.get_event_loop().time())}"
    
    # Test 1: Initial greeting
    result = await booking_agent.chat('My name is Test User, 9998887777', session)
    print(f"Test 1 - Response: {result['response'][:200]}")
    print(f"  Step: {result['step']}")
    
    # Test 2: Select provider
    result = await booking_agent.chat('1', session)
    print(f"\nTest 2 - Response: {result['response'][:200]}")
    print(f"  Step: {result['step']}")
    
    # Test 3: Date
    result = await booking_agent.chat('tomorrow', session)
    print(f"\nTest 3 - Response: {result['response'][:200]}")
    print(f"  Step: {result['step']}")
    
    # Test 4: Slot selection
    if 'slots' in result and result['slots']:
        result = await booking_agent.chat('slot 1', session)
        print(f"\nTest 4 - Response: {result['response'][:200]}")
        print(f"  Step: {result['step']}")
        
        # Test 5: Confirm - should show recap first
        result = await booking_agent.chat('yes', session)
        print(f"\nTest 5 (first yes) - Response: {result['response'][:200]}")
        print(f"  Step: {result['step']}")
        print(f"  Booking: {result.get('booking')}")
        
        # Test 6: Second yes - should book
        if not result.get('booking'):
            result = await booking_agent.chat('yes', session)
            print(f"\nTest 6 (second yes) - Response: {result['response'][:200]}")
            print(f"  Step: {result['step']}")
            print(f"  Booking: {result.get('booking')}")


if __name__ == "__main__":
    asyncio.run(test())