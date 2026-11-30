"""Test availability endpoint."""
import asyncio
import httpx


async def test():
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get('http://localhost:8000/availability/?provider_id=1&service_id=1&date=2026-12-01')
        print(f"Availability: {r.status_code}")
        if r.status_code == 200:
            print(r.json())
        else:
            print(r.text)


if __name__ == "__main__":
    asyncio.run(test())