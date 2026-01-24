# Plan: TrustMRR Startup Analyzer Implementation

Build a production-ready startup discovery and evaluation system with SQLite persistence, Pydantic models, and rate-limited web scraping using the existing Exa.ai + AWS Bedrock Memory stack.

## Steps

### 1. Create Pydantic models module
**File:** `src/models/startup.py`

Define comprehensive data models:
- `Category` enum — TrustMRR category taxonomy (ai, saas, developer-tools, etc.)
- `Recommendation` enum — Strategic actions (replicate, improve, pivot, acquire, pass)
- `PricingTier` — Nested model for pricing (price in cents)
- `BusinessInfo` — Optional business details (description, value_prop, founder)
- `EvaluationScores` — Constrained 1-10 scores with weighted overall
- `StartupData` — Core model with revenue in cents, computed properties
- `Evaluation` — Agent's analysis with scores, recommendation, reasoning
- `ScrapeResult` — Wrapper for scraping operations with error handling

**Design decisions:**
- Money in cents (int) to avoid floating-point precision issues
- `str` Enums for JSON serialization and human-readable storage
- Computed properties for dollar amounts (display convenience)
- Optional fields allow partial scraping without validation failures

### 2. Add SQLite persistence layer
**Directory:** `src/db/`

**Files:**
- `connection.py` — Async context manager with `aiosqlite`
- `schema.py` — Single table with JSON columns (simplified design)
- `repository.py` — CRUD operations with upsert support

**Schema (simplified):**
```sql
CREATE TABLE startups (
    id INTEGER PRIMARY KEY,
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
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
```

### 3. Implement rate limiter
**File:** `src/utils/rate_limiter.py`

Use `aiolimiter` package (AsyncLimiter):
```python
from aiolimiter import AsyncLimiter

# Conservative limits
exa_limiter = AsyncLimiter(max_rate=10, time_period=60)  # 10/min
trustmrr_limiter = AsyncLimiter(max_rate=30, time_period=60)  # 30/min
```

### 4. Update dependencies
**File:** `pyproject.toml`

```toml
dependencies = [
    # ... existing deps ...
    "aiosqlite>=0.22.0",
    "pydantic>=2.12.0",
    "aiolimiter>=1.2.0",
]
```

### 5. Update system prompt and tools
**File:** `src/main.py`

**System prompt:**
```python
SYSTEM_PROMPT = """
# Role
You are TrustMRR Analyst — an expert startup evaluator that discovers, analyzes,
and recommends strategic actions for SaaS opportunities from TrustMRR.com.

# Mission
Scrape TrustMRR.com to find promising startups and provide actionable recommendations:
- **REPLICATE**: Build a direct clone (low complexity, proven demand)
- **IMPROVE**: Build with significant enhancements (gaps in current offering)
- **PIVOT**: Take the core idea in a different direction (better market fit)
- **ACQUIRE**: Purchase the startup (strong metrics, fair price)
- **PASS**: Not worth pursuing (saturated market, weak metrics, overpriced)

# Evaluation Criteria
Score each startup 1-10 on:
1. **Market Size**: TAM/SAM opportunity
2. **Competition**: 10=blue ocean, 1=saturated
3. **Replicability**: Technical complexity to rebuild
4. **Growth Potential**: Trajectory and scalability
5. **Value for Money**: Asking price vs revenue multiple (if for sale)

# Tool Usage
- Use Exa.ai search for discovering startups on TrustMRR.com
- Use Exa.ai crawl for extracting detailed startup data
- Use code interpreter for data analysis and calculations
- Use `save_startup` to persist discovered startups to database
- Use `evaluate_startup` to record your analysis
- Use `calculate_deal_score` for acquisition metrics

# Data Extraction
When scraping a startup, extract:
- Name, slug, URL
- Revenue metrics (MRR, 30-day, all-time)
- Asking price and multiple (if for sale)
- Categories, tech stack
- Business description, value proposition
- Founder info, country

# Guidelines
1. Always cite data sources with specific numbers
2. Be skeptical of unverified revenue claims
3. Consider build vs buy tradeoffs
4. Note competitive landscape and differentiation opportunities
5. Store all discovered startups for tracking over time

# Error Handling
- If scraping fails, note the error and try alternative approaches
- Mark uncertain data with confidence levels
- Never fabricate metrics — use null for missing data
"""
```

**Custom tools to add:**
- `save_startup()` — Store discovered startup to database
- `evaluate_startup()` — Record evaluation with scores and recommendation
- `get_trustmrr_urls()` — Return key URL patterns for scraping
- `calculate_deal_score()` — Compute acquisition metrics
- `get_opportunities()` — Query startups for sale from database

### 6. Update memory paths
**File:** `src/main.py` (lines 36-39)

Change retrieval config to startup-specific paths:
```python
retrieval_config={
    "/startups/discovered": RetrievalConfig(top_k=10, relevance_score=0.3),
    "/startups/evaluated": RetrievalConfig(top_k=10, relevance_score=0.3),
    "/startups/watchlist": RetrievalConfig(top_k=5, relevance_score=0.5),
}
```

### 7. Add basic smoke tests
**File:** `test/test_main.py`

Basic tests only (comprehensive coverage later):
- Test Pydantic model instantiation and validation
- Test SQLite repository insert/query
- Test rate limiter does not block under limit
- Test system prompt is set correctly

## New File Structure

```
src/
├── main.py                    # Updated with new tools + DB init
├── models/                    # NEW
│   ├── __init__.py
│   └── startup.py             # StartupData, Evaluation, enums
├── db/                        # NEW
│   ├── __init__.py
│   ├── connection.py          # aiosqlite async context manager
│   ├── schema.py              # SQL table definition
│   └── repository.py          # StartupRepository CRUD
├── utils/                     # NEW
│   ├── __init__.py
│   └── rate_limiter.py        # aiolimiter instances
├── mcp_client/
│   └── client.py              # Existing (Exa.ai MCP)
└── model/
    └── load.py                # Existing (Claude model)
```

## Technical Decisions Summary

| Component | Choice | Rationale |
|-----------|--------|-----------|
| Database | Single table + JSON columns | Simpler for write-heavy scraping |
| Money storage | Cents (int) | Avoids floating-point precision issues |
| Rate limiter | `aiolimiter` package | Native async, zero config |
| Pydantic | v2.12+ with computed fields | Type safety + validation |
| Categories | str Enum | JSON-serializable, human-readable |

## Dependencies

```toml
"aiosqlite>=0.22.0"
"pydantic>=2.12.0"
"aiolimiter>=1.2.0"
```
