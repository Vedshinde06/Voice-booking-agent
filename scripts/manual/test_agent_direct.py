"""Test the agent directly."""
import asyncio
from app.agents.booking_agent import booking_agent


async def test():
    # Test 1: Initial message
    result = await booking_agent.chat('Hi', 'test-1', user_id=1)
    print(f"Test 1: {result}")

    # Test 2: Provide provider and service
    result = await booking_agent.chat('Provider 1, service 1', 'test-1', user_id=1)
    print(f"Test 2: {result}")

    # Test 3: Provide date
    result = await booking_agent.chat('2026-12-01', 'test-1', user_id=1)
    print(f"Test 3: {result}")

    # Test 4: Select slot
    result = await booking_agent.chat('1', 'test-1', user_id=1)
    print(f"Test 4: {result}")

    # Test 5: Confirm booking
    result = await booking_agent.chat('yes', 'test-1', user_id=1)
    print(f"Test 5: {result}")


if __name__ == "__main__":
    asyncio.run(test())