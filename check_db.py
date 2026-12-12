import asyncio
import asyncpg
import os
from dotenv import load_dotenv

load_dotenv()

from app.core.database import redact_database_url  # noqa: E402  (after load_dotenv)

async def check_db():
    db_url = os.getenv('DATABASE_URL', 'postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_agent')
    db_url = db_url.replace('postgresql+asyncpg://', 'postgresql://')
    print(f'Database: {redact_database_url(db_url)}')
    
    conn = await asyncpg.connect(db_url)
    
    tables = ['providers', 'services', 'users', 'appointments', 'usage_counters']
    for table in tables:
        count = await conn.fetchval(f'SELECT COUNT(*) FROM {table}')
        print(f'{table}: {count} rows')
    
    providers = await conn.fetch('SELECT id, name, specialization, is_active FROM providers ORDER BY id')
    print('\nProviders:')
    for p in providers:
        print(f'  id={p["id"]}, name={p["name"]}, specialization={p["specialization"]}, is_active={p["is_active"]}')
    
    services = await conn.fetch('SELECT id, provider_id, name, duration_minutes, price FROM services ORDER BY id')
    print('\nServices:')
    for s in services:
        print(f'  id={s["id"]}, provider_id={s["provider_id"]}, name={s["name"]}, duration={s["duration_minutes"]}, price={s["price"]}')
    
    await conn.close()

asyncio.run(check_db())