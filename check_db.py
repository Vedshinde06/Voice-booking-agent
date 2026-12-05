import os
os.environ['DATABASE_URL'] = 'postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_agent_test'
from sqlalchemy import create_engine, text
sync_url = 'postgresql://postgres:postgres@localhost:5432/postgres'
engine = create_engine(sync_url, isolation_level='AUTOCOMMIT')
with engine.begin() as conn:
    result = conn.execute(text("SELECT datname FROM pg_database WHERE datname='appointment_agent_test'"))
    print('Database exists:', result.scalar() is not None)
engine.dispose()
