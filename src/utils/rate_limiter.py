"""Rate limiters for API calls."""

from aiolimiter import AsyncLimiter


# Exa.ai API rate limiter - conservative 10 requests per minute
exa_limiter = AsyncLimiter(max_rate=10, time_period=60)

# TrustMRR scraping rate limiter - 30 requests per minute
trustmrr_limiter = AsyncLimiter(max_rate=30, time_period=60)
