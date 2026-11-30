"""
Database connection management for the Appointment Agent.
"""
from collections.abc import Generator
from contextlib import contextmanager

from app.observability.logging_config import get_logger

logger = get_logger(__name__)


class DatabaseConnection:
    """Mock database connection for demonstration."""
    
    def __init__(self):
        self.connected = False
    
    def connect(self):
        self.connected = True
        logger.info("Database connected")
    
    def disconnect(self):
        self.connected = False
        logger.info("Database disconnected")
    
    def execute(self, query: str, params: tuple = ()):
        logger.debug(f"Executing query: {query}")
        return []
    
    def fetchone(self, query: str, params: tuple = ()):
        logger.debug(f"Fetching one: {query}")
    
    def fetchall(self, query: str, params: tuple = ()):
        logger.debug(f"Fetching all: {query}")
        return []


_db_connection: DatabaseConnection | None = None


def init_db() -> None:
    """Initialize the database connection."""
    global _db_connection
    if _db_connection is None:
        _db_connection = DatabaseConnection()
        _db_connection.connect()
        logger.info("Database initialized")


def get_db_connection() -> DatabaseConnection:
    """Get the database connection instance."""
    global _db_connection
    if _db_connection is None:
        init_db()
    return _db_connection


def close_db_connection() -> None:
    """Close the database connection."""
    global _db_connection
    if _db_connection is not None:
        _db_connection.disconnect()
        _db_connection = None
        logger.info("Database connection closed")


@contextmanager
def db_session() -> Generator[DatabaseConnection, None, None]:
    """Context manager for database sessions."""
    conn = get_db_connection()
    try:
        yield conn
    except Exception as e:
        logger.error(f"Database session error: {e}")
        raise
    finally:
        pass