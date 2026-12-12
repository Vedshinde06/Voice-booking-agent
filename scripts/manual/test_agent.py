"""Test script for the agent chat endpoint."""
import asyncio
import httpx


async def test():
    async with httpx.AsyncClient(timeout=30.0) as client:
        # Test agent chat - first message
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Hi, I want to book an appointment',
                'session_id': 'test-123',
                'user_id': 1,
            }
        )
        print(f"Chat 1: {r.status_code}")
        if r.status_code == 200:
            print(r.json())
        else:
            print(r.text)

        # Provide provider and service
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'Provider 1, service 1',
                'session_id': 'test-123',
                'user_id': 1,
            }
        )
        print(f"Chat 2: {r.status_code}")
        if r.status_code == 200:
            print(r.json())
        else:
            print(r.text)

        # Provide date
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': '2026-12-01',
                'session_id': 'test-123',
                'user_id': 1,
            }
        )
        print(f"Chat 3: {r.status_code}")
        if r.status_code == 200:
            print(r.json())
        else:
            print(r.text)

        # Select slot
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': '1',
                'session_id': 'test-123',
                'user_id': 1,
            }
        )
        print(f"Chat 4: {r.status_code}")
        if r.status_code == 200:
            print(r.json())
        else:
            print(r.text)

        # Confirm booking
        r = await client.post(
            'http://localhost:8000/agent/chat',
            json={
                'message': 'yes',
                'session_id': 'test-123',
                'user_id': 1,
            }
        )
        print(f"Chat 5: {r.status_code}")
        if r.status_code == 200:
            print(r.json())
        else:
            print(r.text)


if __name__ == "__main__":
    asyncio.run(test())