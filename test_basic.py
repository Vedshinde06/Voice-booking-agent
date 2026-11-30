"""Test basic endpoints."""
import asyncio
import httpx


async def test():
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get('http://localhost:8000/health')
        print(f"Health: {r.status_code} - {r.json()}")
        r = await client.get('http://localhost:8000/docs')
        print(f"Docs: {r.status_code}")


if __name__ == "__main__":
    asyncio.run(test())