"""Test two messages in same session."""
import asyncio
import httpx
import json


async def test():
    async with httpx.AsyncClient(timeout=120.0) as client:
        # First message
        print("=== First message ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Hi',
                'session_id': 'two-msg-test-1',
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

        # Second message
        print("\n=== Second message ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Provider 1',
                'session_id': 'two-msg-test-1',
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