"""Rate limiters for API calls."""

from aiolimiter import AsyncLimiter

# Exa.ai API rate limiter - conservative 5 requests per minute (optimized for dual-model)
exa_limiter = AsyncLimiter(max_rate=5, time_period=60)

# TrustMRR scraping rate limiter - 30 requests per minute
trustmrr_limiter = AsyncLimiter(max_rate=30, time_period=60)
