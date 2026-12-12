"""Test database connection directly."""
import asyncio
import os
os.environ['DATABASE_URL'] = 'postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_agent_test'
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy import text
from app.services.usage import consume

async def test():
    # Test with connect_args like test_engine fixture
    engine = create_async_engine(
        os.environ['DATABASE_URL'],
        echo=True,
        pool_pre_ping=True,
        poolclass=None,
        connect_args={
            "prepared_statement_cache_size": 0,
            "ssl": False,
            "gsslib": "sspi",
        },
    )
    session_maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        result = await consume(session, 'voice_session', 15)
        print(f'Consume result: {result}')
    await engine.dispose()

asyncio.run(test())
