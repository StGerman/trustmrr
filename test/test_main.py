"""Basic smoke tests for TrustMRR components."""

import sys
from pathlib import Path

import pytest

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))


class TestPydanticModels:
    """Test Pydantic model instantiation and validation."""

    def test_category_enum(self):
        """Test Category enum values."""
        from models.startup import Category

        assert Category.AI.value == "ai"
        assert Category.SAAS.value == "saas"
        assert Category.DEVELOPER_TOOLS.value == "developer-tools"

    def test_recommendation_enum(self):
        """Test Recommendation enum values."""
        from models.startup import Recommendation

        assert Recommendation.REPLICATE.value == "replicate"
        assert Recommendation.IMPROVE.value == "improve"
        assert Recommendation.PIVOT.value == "pivot"
        assert Recommendation.ACQUIRE.value == "acquire"
        assert Recommendation.PASS.value == "pass"

    def test_pricing_tier_model(self):
        """Test PricingTier model with computed field."""
        from models.startup import PricingTier

        tier = PricingTier(name="Pro", price_cents=4999, interval="month")
        assert tier.price_dollars == 49.99
        assert tier.name == "Pro"
        assert tier.interval == "month"

    def test_startup_data_model(self):
        """Test StartupData model creation."""
        from models.startup import Category, StartupData

        startup = StartupData(
            slug="test-startup",
            name="Test Startup",
            url="https://test.com",
            mrr_cents=10000,
            categories=[Category.SAAS],
        )

        assert startup.slug == "test-startup"
        assert startup.mrr_dollars == 100.0
        assert len(startup.categories) == 1

    def test_evaluation_scores_overall(self):
        """Test EvaluationScores overall calculation."""
        from models.startup import EvaluationScores

        scores = EvaluationScores(
            market_size=8,
            competition=7,
            replicability=6,
            growth_potential=9,
            value_for_money=8,
        )

        assert scores.overall > 0
        assert scores.overall <= 10


class TestDatabaseLayer:
    """Test SQLite database operations."""

    @pytest.mark.asyncio
    async def test_database_connection(self):
        """Test database connection context manager."""
        from db.connection import get_db_connection

        async with get_db_connection() as conn:
            assert conn is not None
            cursor = await conn.execute("SELECT 1")
            result = await cursor.fetchone()
            assert result[0] == 1

    @pytest.mark.asyncio
    async def test_database_initialization(self):
        """Test database schema initialization."""
        from db.connection import get_db_connection
        from db.schema import initialize_database

        async with get_db_connection() as conn:
            await initialize_database(conn)

            # Check that startups table exists
            cursor = await conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='startups'"
            )
            result = await cursor.fetchone()
            assert result is not None
            assert result[0] == "startups"

    @pytest.mark.asyncio
    async def test_repository_upsert(self):
        """Test repository upsert operation."""
        from db.connection import get_db_connection
        from db.repository import StartupRepository
        from db.schema import initialize_database
        from models.startup import Category, StartupData

        async with get_db_connection() as conn:
            await initialize_database(conn)
            repo = StartupRepository(conn)

            startup = StartupData(
                slug="test-repo-startup",
                name="Test Repo Startup",
                url="https://test-repo.com",
                mrr_cents=5000,
                categories=[Category.SAAS],
            )

            row_id = await repo.upsert_startup(startup)
            # Note: lastrowid may be 0 on UPDATE, so we check retrieval instead
            assert row_id >= 0

            # Verify retrieval
            retrieved = await repo.get_startup_by_slug("test-repo-startup")
            assert retrieved is not None
            assert retrieved["name"] == "Test Repo Startup"


class TestRateLimiter:
    """Test rate limiter configuration."""

    def test_exa_limiter_exists(self):
        """Test Exa limiter is configured (5 req/min for dual-model optimization)."""
        from utils.rate_limiter import exa_limiter

        assert exa_limiter is not None
        assert exa_limiter.max_rate == 5  # Reduced for cache-aware batch processing
        assert exa_limiter.time_period == 60

    def test_trustmrr_limiter_exists(self):
        """Test TrustMRR limiter is configured."""
        from utils.rate_limiter import trustmrr_limiter

        assert trustmrr_limiter is not None
        assert trustmrr_limiter.max_rate == 30
        assert trustmrr_limiter.time_period == 60


class TestMainConfiguration:
    """Test main.py configuration."""

    def test_system_prompt_defined(self):
        """Test that SYSTEM_PROMPT is defined."""
        from main import SYSTEM_PROMPT

        assert SYSTEM_PROMPT is not None
        assert "TrustMRR Analyst" in SYSTEM_PROMPT
        assert "REPLICATE" in SYSTEM_PROMPT

    def test_custom_tools_defined(self):
        """Test that custom tools are defined."""
        from main import (
            calculate_deal_score,
            evaluate_startup,
            get_opportunities,
            get_trustmrr_urls,
            save_startup,
        )

        assert save_startup is not None
        assert evaluate_startup is not None
        assert get_opportunities is not None
        assert calculate_deal_score is not None
        assert get_trustmrr_urls is not None
