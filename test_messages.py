"""Test different messages."""
import asyncio
import httpx
import json


async def test():
    async with httpx.AsyncClient(timeout=120.0) as client:
        # Test 1: Initial message
        print("=== Test 1: Initial message ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Hi, I want to book an appointment',
                'session_id': 'msg-test-1',
                'user_id': 1,
            }
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            result = r.json()
            print(result['response'][:200])
        else:
            print(r.text)

        await asyncio.sleep(1)

        # Test 2: Simple provider message
        print("\n=== Test 2: '1' ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': '1',
                'session_id': 'msg-test-1',
                'user_id': 1,
            }
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            result = r.json()
            print(result['response'][:200])
        else:
            print(r.text)

        await asyncio.sleep(1)

        # Test 3: Provider message
        print("\n=== Test 3: 'provider 1' ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'provider 1',
                'session_id': 'msg-test-1',
                'user_id': 1,
            }
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            result = r.json()
            print(result['response'][:200])
        else:
            print(r.text)


if __name__ == "__main__":
    asyncio.run(test())