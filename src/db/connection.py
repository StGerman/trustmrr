"""Async database connection management."""

import os
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite


# Default database path (can be overridden with env var)
DEFAULT_DB_PATH = Path.home() / ".trustmrr" / "trustmrr.db"
DB_PATH = Path(os.getenv("TRUSTMRR_DB_PATH", str(DEFAULT_DB_PATH)))


@asynccontextmanager
async def get_db_connection():
    """
    Async context manager for database connections.

    Usage:
        async with get_db_connection() as db:
            cursor = await db.execute("SELECT * FROM startups")
            rows = await cursor.fetchall()
    """
    # Ensure parent directory exists
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Connect to database
    conn = await aiosqlite.connect(str(DB_PATH))
    conn.row_factory = aiosqlite.Row  # Enable dict-like row access

    try:
        yield conn
    finally:
        await conn.close()
