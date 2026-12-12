import asyncio
import asyncpg

async def test():
    try:
        conn = await asyncpg.connect('postgresql://postgres:postgres@localhost:5432/appointment_agent')
        print('Connected successfully')
        await conn.close()
    except Exception as e:
        print(f'Error: {e}')

asyncio.run(test())