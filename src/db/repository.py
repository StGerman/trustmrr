"""Repository for startup CRUD operations."""

import json
from typing import Optional

import aiosqlite

from models.startup import Evaluation, StartupData


class StartupRepository:
    """Repository for managing startup data."""

    def __init__(self, conn: aiosqlite.Connection):
        """Initialize repository with database connection."""
        self.conn = conn

    async def upsert_startup(self, startup: StartupData) -> int:
        """
        Insert or update a startup record.

        Args:
            startup: StartupData instance

        Returns:
            The row id of the inserted/updated startup
        """
        query = """
        INSERT INTO startups (
            slug, name, url, revenue_30d_cents, mrr_cents, asking_price_cents,
            categories, pricing_tiers, tech_stack, business_info, is_for_sale, scraped_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
            name = excluded.name,
            url = excluded.url,
            revenue_30d_cents = excluded.revenue_30d_cents,
            mrr_cents = excluded.mrr_cents,
            asking_price_cents = excluded.asking_price_cents,
            categories = excluded.categories,
            pricing_tiers = excluded.pricing_tiers,
            tech_stack = excluded.tech_stack,
            business_info = excluded.business_info,
            is_for_sale = excluded.is_for_sale,
            scraped_at = excluded.scraped_at
        """

        # Serialize complex fields to JSON
        categories_json = json.dumps([cat.value for cat in startup.categories])
        pricing_tiers_json = json.dumps([tier.model_dump() for tier in startup.pricing_tiers])
        tech_stack_json = json.dumps(startup.tech_stack)
        business_info_json = json.dumps(
            startup.business_info.model_dump() if startup.business_info else None
        )

        cursor = await self.conn.execute(
            query,
            (
                startup.slug,
                startup.name,
                startup.url,
                startup.revenue_30d_cents,
                startup.mrr_cents,
                startup.asking_price_cents,
                categories_json,
                pricing_tiers_json,
                tech_stack_json,
                business_info_json,
                1 if startup.is_for_sale else 0,
                startup.scraped_at.isoformat(),
            ),
        )
        await self.conn.commit()
        return cursor.lastrowid

    async def update_evaluation(self, evaluation: Evaluation) -> None:
        """
        Update the evaluation for a startup.

        Args:
            evaluation: Evaluation instance
        """
        query = """
        UPDATE startups
        SET evaluation = ?
        WHERE slug = ?
        """

        evaluation_json = json.dumps(evaluation.model_dump(mode="json"))

        await self.conn.execute(query, (evaluation_json, evaluation.startup_slug))
        await self.conn.commit()

    async def get_startup_by_slug(self, slug: str) -> Optional[dict]:
        """
        Retrieve a startup by slug.

        Args:
            slug: Startup slug

        Returns:
            Dict with startup data or None if not found
        """
        query = "SELECT * FROM startups WHERE slug = ?"
        cursor = await self.conn.execute(query, (slug,))
        row = await cursor.fetchone()

        if row:
            return dict(row)
        return None

    async def get_startups_for_sale(self, limit: int = 50) -> list[dict]:
        """
        Get startups that are currently for sale.

        Args:
            limit: Maximum number of results

        Returns:
            List of startup dicts
        """
        query = """
        SELECT * FROM startups
        WHERE is_for_sale = 1
        ORDER BY scraped_at DESC
        LIMIT ?
        """
        cursor = await self.conn.execute(query, (limit,))
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def get_all_startups(self, limit: int = 100) -> list[dict]:
        """
        Get all startups.

        Args:
            limit: Maximum number of results

        Returns:
            List of startup dicts
        """
        query = """
        SELECT * FROM startups
        ORDER BY scraped_at DESC
        LIMIT ?
        """
        cursor = await self.conn.execute(query, (limit,))
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]

    async def search_by_category(self, category: str, limit: int = 50) -> list[dict]:
        """
        Search startups by category.

        Args:
            category: Category to search for
            limit: Maximum number of results

        Returns:
            List of startup dicts
        """
        query = """
        SELECT * FROM startups
        WHERE categories LIKE ?
        ORDER BY scraped_at DESC
        LIMIT ?
        """
        cursor = await self.conn.execute(query, (f'%"{category}"%', limit))
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
