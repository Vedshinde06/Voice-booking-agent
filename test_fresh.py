"""Test with a fresh session - longer timeout."""
import asyncio
import httpx
import json


async def test():
    async with httpx.AsyncClient(timeout=300.0) as client:  # 5 minute timeout
        # Test with a fresh session
        print("=== Fresh session test ===")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Hi',
                'session_id': 'fresh-test-2',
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