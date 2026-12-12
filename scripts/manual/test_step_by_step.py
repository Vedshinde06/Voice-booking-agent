"""Test step by step with delay."""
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
                'session_id': 'step-test-1',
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

        # Test 2: Provide provider and service
        print("\n=== Test 2: Provider and service ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Provider 1, service 1',
                'session_id': 'step-test-1',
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

        # Test 3: Provide date
        print("\n=== Test 3: Date ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': '2026-12-01',
                'session_id': 'step-test-1',
                'user_id': 1,
            }
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            result = r.json()
            print(result['response'][:300])
        else:
            print(r.text)


if __name__ == "__main__":
    asyncio.run(test())