"""Test health endpoint."""
import asyncio
import httpx


async def test():
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get('http://localhost:8000/health')
        print(f"Health: {r.status_code} - {r.json()}")


if __name__ == "__main__":
    asyncio.run(test())