"""Test the full agent flow via HTTP."""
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
                'message': 'Hi, I want to book an appointment',
                'session_id': 'flow-test-3',
                'user_id': 1,
            }
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            result = r.json()
            print(result['response'][:200])
        else:
            print(r.text)

        await asyncio.sleep(2)

        # Test 2: Provide provider and service
        print("\n=== Test 2: Provider and service ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Provider 1, service 1',
                'session_id': 'flow-test-3',
                'user_id': 1,
            }
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            result = r.json()
            print(result['response'][:200])
        else:
            print(r.text)

        await asyncio.sleep(2)

        # Test 3: Provide date
        print("\n=== Test 3: Date ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': '2026-12-01',
                'session_id': 'flow-test-3',
                'user_id': 1,
            }
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            result = r.json()
            print(result['response'][:300])
        else:
            print(r.text)

        await asyncio.sleep(2)

        # Test 4: Select slot
        print("\n=== Test 4: Select slot ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': '1',
                'session_id': 'flow-test-3',
                'user_id': 1,
            }
        )
        print(f"Status: {r.status_code}")
        if r.status_code == 200:
            result = r.json()
            print(result['response'][:300])
        else:
            print(r.text)

        await asyncio.sleep(2)

        # Test 5: Confirm booking
        print("\n=== Test 5: Confirm booking ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'yes',
                'session_id': 'flow-test-3',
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