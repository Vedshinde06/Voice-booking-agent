"""Test agent directly in process."""
import asyncio
from app.agents.booking_agent import booking_agent


async def test():
    print("=== Test 1: Initial message ===")
    result = await booking_agent.chat('Hi', 'inprocess-test-1', user_id=1)
    print(f"Step: {result['step']}")
    print(f"Response: {result['response'][:200]}")

    print("\n=== Test 2: Provider 1 ===")
    result = await booking_agent.chat('Provider 1', 'inprocess-test-1', user_id=1)
    print(f"Step: {result['step']}")
    print(f"Response: {result['response'][:200]}")


if __name__ == "__main__":
    asyncio.run(test())