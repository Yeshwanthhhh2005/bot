"""
Shared pytest fixtures.
Resets the global asyncpg pool between tests so each test gets a fresh
event-loop-bound pool. Without this, a pool created in test N's event loop
would be reused by test N+1 (different event loop), causing:
    RuntimeError: Event loop is closed
"""
import pytest


@pytest.fixture(autouse=True)
def reset_db_pool():
    """Force pool re-init for every test; prevents closed-event-loop crashes."""
    import server.database as db
    db._pool = None
    yield
    db._pool = None
