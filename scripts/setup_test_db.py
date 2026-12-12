from sqlalchemy import create_engine, text
from app.core.base import Base

# Import models to register them with Base.metadata
from app.models import appointment, provider, service, user, usage  # noqa: F401

# Connect to postgres to create test database
admin_engine = create_engine('postgresql://postgres:postgres@localhost:5432/postgres', isolation_level='AUTOCOMMIT')
with admin_engine.connect() as conn:
    result = conn.execute(text("SELECT 1 FROM pg_database WHERE datname = 'appointment_agent_test'"))
    if not result.scalar():
        conn.execute(text('CREATE DATABASE "appointment_agent_test"'))
        print('Created test database')
    else:
        print('Test database already exists')
admin_engine.dispose()

# Now create tables
test_engine = create_engine('postgresql://postgres:postgres@localhost:5432/appointment_agent_test')
Base.metadata.create_all(test_engine)
print('Created tables')
test_engine.dispose()