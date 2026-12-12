"""Test the HTTP endpoint with longer timeout and error details."""
import asyncio
import httpx
import json


async def test():
    async with httpx.AsyncClient(timeout=120.0) as client:
        # Test agent chat - first message
        print("Sending request...")
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Hi, I want to book an appointment',
                'session_id': 'http-test-1',
                'user_id': 1,
            }
        )
        print(f"Chat 1: {r.status_code}")
        if r.status_code == 200:
            print(r.json())
        else:
            print(r.text)
            print("Headers:", r.headers)


if __name__ == "__main__":
    asyncio.run(test())