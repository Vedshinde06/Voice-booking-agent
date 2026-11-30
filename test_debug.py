"""Debug test with detailed output."""
import asyncio
import httpx
import json


async def test():
    async with httpx.AsyncClient(timeout=300.0) as client:
        # Test 1: Initial message
        print("=== Test 1: Initial message ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Hi',
                'session_id': 'debug-test-1',
                'user_id': 1,
            }
        )
        print(f"Status: {r.status_code}")
        print(f"Headers: {dict(r.headers)}")
        if r.status_code == 200:
            result = r.json()
            print(f"Response: {result['response'][:200]}")
            print(f"Step: {result['step']}")
        else:
            print(r.text)

        await asyncio.sleep(2)

        # Test 2: Second message
        print("\n=== Test 2: Provider 1 ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Provider 1',
                'session_id': 'debug-test-1',
                'user_id': 1,
            }
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            result = r.json()
            print(f"Response: {result['response'][:200]}")
            print(f"Step: {result['step']}")
        else:
            print(r.text)


if __name__ == "__main__":
    asyncio.run(test())