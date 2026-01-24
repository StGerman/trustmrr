"""Database schema definition and initialization."""

import aiosqlite


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS startups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    revenue_30d_cents INTEGER,
    mrr_cents INTEGER,
    asking_price_cents INTEGER,
    categories JSON,
    pricing_tiers JSON,
    tech_stack JSON,
    business_info JSON,
    evaluation JSON,
    is_for_sale INTEGER DEFAULT 0,
    scraped_at TEXT NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_startups_slug ON startups(slug);
CREATE INDEX IF NOT EXISTS idx_startups_is_for_sale ON startups(is_for_sale);
CREATE INDEX IF NOT EXISTS idx_startups_scraped_at ON startups(scraped_at);

-- Trigger to update updated_at timestamp
CREATE TRIGGER IF NOT EXISTS update_startups_timestamp
AFTER UPDATE ON startups
BEGIN
    UPDATE startups SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
END;
"""


async def initialize_database(conn: aiosqlite.Connection) -> None:
    """
    Initialize the database schema.

    Args:
        conn: Active database connection
    """
    await conn.executescript(SCHEMA_SQL)
    await conn.commit()
