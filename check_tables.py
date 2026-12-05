import os
os.environ['DATABASE_URL'] = 'postgresql+asyncpg://postgres:postgres@localhost:5432/appointment_agent_test'
from sqlalchemy import create_engine, text
sync_url = 'postgresql://postgres:postgres@localhost:5432/appointment_agent_test'
engine = create_engine(sync_url)
with engine.begin() as conn:
    result = conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema='public'"))
    tables = [row[0] for row in result]
    print('Tables:', tables)
engine.dispose()
