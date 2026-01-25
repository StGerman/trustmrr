"""Tests for the dual-model cache-aware scraping architecture."""

import os

import pytest

# These tests require either LOCAL_DEV=1 with .env.local containing ANTHROPIC_API_KEY,
# or valid AWS credentials for Bedrock AgentCore identity service
SKIP_MODEL_TESTS = os.getenv("LOCAL_DEV") != "1"


class TestDualModelArchitecture:
    """Test dual-model routing and agent factory functions."""

    @pytest.mark.skipif(SKIP_MODEL_TESTS, reason="Requires LOCAL_DEV=1 with .env.local")
    def test_haiku_model_loader(self):
        """Test Haiku model loader returns correct model ID."""
        from model.load import load_haiku_model

        model = load_haiku_model()
        assert model.config.get("model_id") == "claude-haiku-4-5-20250929"
        assert model.config.get("max_tokens") == 3000

    @pytest.mark.skipif(SKIP_MODEL_TESTS, reason="Requires LOCAL_DEV=1 with .env.local")
    def test_sonnet_model_loader(self):
        """Test Sonnet model loader returns correct model ID."""
        from model.load import load_model

        model = load_model()
        assert model.config.get("model_id") == "claude-sonnet-4-5-20250929"
        assert model.config.get("max_tokens") == 5000

    def test_system_prompts_defined(self):
        """Test both system prompts are defined."""
        from main import SCRAPING_SYSTEM_PROMPT, SYSTEM_PROMPT

        assert SYSTEM_PROMPT is not None
        assert len(SYSTEM_PROMPT) > 100
        assert "Cache Strategy" in SYSTEM_PROMPT

        assert SCRAPING_SYSTEM_PROMPT is not None
        assert len(SCRAPING_SYSTEM_PROMPT) > 100
        assert "Cache-First Workflow" in SCRAPING_SYSTEM_PROMPT


class TestRequestClassification:
    """Test request classification for routing."""

    def test_classify_scraping_request(self):
        """Test scraping keywords are detected."""
        from main import classify_request

        assert classify_request("scrape TrustMRR leaderboard") == "haiku"
        assert classify_request("extract startup data") == "haiku"
        assert classify_request("crawl the for-sale page") == "haiku"
        assert classify_request("fetch all AI startups") == "haiku"
        assert classify_request("discover new SaaS companies") == "haiku"

    def test_classify_evaluation_request(self):
        """Test evaluation keywords with slugs trigger sonnet_or_pipeline."""
        from main import classify_request

        assert classify_request("evaluate rezi startup") == "sonnet_or_pipeline"
        assert classify_request("analyze startup-xyz performance") == "sonnet_or_pipeline"
        assert classify_request("recommend which to acquire") == "sonnet_or_pipeline"

    def test_classify_pipeline_request(self):
        """Test mixed keywords trigger pipeline."""
        from main import classify_request

        assert classify_request("scrape and evaluate top startups") == "pipeline"
        assert classify_request("discover then analyze AI companies") == "pipeline"
        assert classify_request("fetch startups and recommend acquisitions") == "pipeline"

    def test_classify_general_request(self):
        """Test general queries default to general routing."""
        from main import classify_request

        assert classify_request("what is TrustMRR?") == "general"
        assert classify_request("how does the acquisition process work?") == "general"
        assert classify_request("explain MRR multiples") == "general"


class TestCostMetrics:
    """Test cost tracking functionality."""

    def test_cost_metrics_initialization(self):
        """Test CostMetrics dataclass initializes correctly."""
        from main import CostMetrics

        metrics = CostMetrics()
        assert metrics.haiku_input_tokens == 0
        assert metrics.haiku_output_tokens == 0
        assert metrics.sonnet_input_tokens == 0
        assert metrics.sonnet_output_tokens == 0
        assert metrics.cache_hits == 0
        assert metrics.api_calls_saved == 0

    def test_cost_calculations(self):
        """Test cost calculations are correct."""
        from main import CostMetrics

        metrics = CostMetrics(
            haiku_input_tokens=100_000,
            haiku_output_tokens=50_000,
            sonnet_input_tokens=100_000,
            sonnet_output_tokens=50_000,
        )

        # Haiku: $0.25/MTok input + $1.25/MTok output
        expected_haiku = (100_000 * 0.25 + 50_000 * 1.25) / 1_000_000
        assert abs(metrics.haiku_cost - expected_haiku) < 0.0001

        # Sonnet: $3/MTok input + $15/MTok output
        expected_sonnet = (100_000 * 3 + 50_000 * 15) / 1_000_000
        assert abs(metrics.sonnet_cost - expected_sonnet) < 0.0001

    def test_cost_metrics_to_dict(self):
        """Test cost metrics serialization."""
        from main import CostMetrics

        metrics = CostMetrics(cache_hits=10, api_calls_saved=10)
        result = metrics.to_dict()

        assert "haiku_cost_usd" in result
        assert "sonnet_cost_usd" in result
        assert "total_cost_usd" in result
        assert result["cache_hits"] == 10
        assert result["api_calls_saved"] == 10


class TestNewTools:
    """Test new tools defined for dual-model architecture."""

    def test_plan_scraping_batch_exists(self):
        """Test plan_scraping_batch tool is defined."""
        from main import plan_scraping_batch

        assert plan_scraping_batch is not None
        assert callable(plan_scraping_batch)

    def test_get_cost_metrics_exists(self):
        """Test get_cost_metrics tool is defined."""
        from main import get_cost_metrics

        assert get_cost_metrics is not None
        assert callable(get_cost_metrics)

    def test_get_cost_metrics_returns_json(self):
        """Test get_cost_metrics returns valid JSON."""
        import json

        from main import get_cost_metrics

        result = get_cost_metrics()
        data = json.loads(result)

        assert "haiku_cost_usd" in data
        assert "sonnet_cost_usd" in data
        assert "total_cost_usd" in data


class TestAgentFactories:
    """Test agent factory functions."""

    def test_agent_factory_functions_exist(self):
        """Test all agent factory functions are defined."""
        from main import (
            create_evaluation_agent,
            create_general_agent,
            create_scraping_agent,
        )

        assert callable(create_scraping_agent)
        assert callable(create_evaluation_agent)
        assert callable(create_general_agent)


class TestRateLimiterUpdate:
    """Test rate limiter configuration for dual-model architecture."""

    def test_exa_limiter_reduced_rate(self):
        """Test Exa limiter is reduced to 5 req/min for batch optimization."""
        from utils.rate_limiter import exa_limiter

        assert exa_limiter.max_rate == 5
        assert exa_limiter.time_period == 60
