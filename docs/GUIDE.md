# TrustMRR Startup Analyzer - Engineering Guide

> **Mission:** Scrape TrustMRR.com to discover startups, evaluate opportunities, and recommend strategic actions.

## Architecture Overview

```text
┌─────────────────────────────────────────────────────────────────────┐
│                         Bedrock AgentCore                           │
│  ┌───────────────┐  ┌─────────────┐  ┌───────────────────────────┐ │
│  │ Claude Sonnet │  │   Memory    │  │     Code Interpreter      │ │
│  │     4.5       │  │  STM + LTM  │  │                           │ │
│  └───────┬───────┘  └──────┬──────┘  └───────────────────────────┘ │
└──────────┼─────────────────┼────────────────────────────────────────┘
           │                 │
           ▼                 ▼
┌──────────────────────────────────────┐
│           Strands Agent              │
│  ┌────────────────────────────────┐  │
│  │        Custom Tools            │  │
│  │  • save_startup()              │  │
│  │  • evaluate_startup()          │  │
│  │  • get_opportunities()         │  │
│  │  • calculate_deal_score()      │  │
│  └────────────────────────────────┘  │
└──────────────┬───────────────────────┘
               │
    ┌──────────┴──────────┐
    ▼                     ▼
┌────────────┐    ┌───────────────┐
│  Exa.ai    │    │    SQLite     │
│  MCP Client│    │  Persistence  │
└────────────┘    └───────────────┘
```

## Key Components

| Component         | File                        | Purpose                                             |
| ----------------- | --------------------------- | --------------------------------------------------- |
| **Models**        | `src/models/startup.py`     | Pydantic v2 data validation, enums, computed fields |
| **Database**      | `src/db/`                   | Async SQLite with aiosqlite, CRUD operations        |
| **Rate Limiters** | `src/utils/rate_limiter.py` | Exa.ai (10/min), TrustMRR (30/min)                  |
| **Agent**         | `src/main.py`               | System prompt, custom tools, memory config          |
| **MCP Client**    | `src/mcp_client/client.py`  | Exa.ai search/crawl integration                     |

## Data Flow: Scraping 100 Startups

```mermaid
sequenceDiagram
    participant User
    participant Agent
    participant Exa as Exa.ai MCP
    participant DB as SQLite

    User->>Agent: "Scrape top 100 startups from Leaderboard"

    Agent->>Exa: search("site:trustmrr.com/leaderboard")
    Exa-->>Agent: Leaderboard HTML

    loop For each startup (batches of 10)
        Agent->>Exa: crawl(startup_url)
        Exa-->>Agent: Startup page HTML
        Agent->>Agent: Extract: name, MRR, price, categories
        Agent->>DB: save_startup(startup_data)
        DB-->>Agent: row_id
    end

    Agent->>Agent: Evaluate each startup (5 criteria)
    Agent->>DB: update_evaluation(slug, scores)

    Agent-->>User: "Processed 100 startups. Top opportunities: ..."
```

## Data Flow: Evaluation Pipeline

```mermaid
sequenceDiagram
    participant Agent
    participant DB as SQLite
    participant Memory as Bedrock Memory

    Agent->>DB: get_all_startups()
    DB-->>Agent: List of StartupData

    loop For each startup
        Agent->>Agent: Score 5 criteria (1-10)
        Note right of Agent: market_size (25%)<br/>competition (20%)<br/>replicability (20%)<br/>growth_potential (25%)<br/>value_for_money (10%)

        Agent->>Agent: Determine recommendation
        Note right of Agent: REPLICATE | IMPROVE<br/>PIVOT | ACQUIRE | PASS

        Agent->>DB: evaluate_startup(slug, scores, recommendation)
        Agent->>Memory: Store in /startups/evaluated
    end

    Agent->>DB: get_startups_for_sale(min_arr=50000)
    Agent-->>Agent: Rank acquisition targets
```

## Core Data Models

```python
# Categories (12 types)
class Category(str, Enum):
    AI = "ai"
    SAAS = "saas"
    DEVELOPER_TOOLS = "developer-tools"
    ECOMMERCE = "ecommerce"
    # ... 8 more

# Strategic recommendations
class Recommendation(str, Enum):
    REPLICATE = "replicate"    # Build competitor
    IMPROVE = "improve"        # Better version
    PIVOT = "pivot"            # Adjacent market
    ACQUIRE = "acquire"        # Buy the startup
    PASS = "pass"              # Skip

# Core startup data (money stored in cents!)
class StartupData(BaseModel):
    slug: str                  # Unique identifier
    name: str
    url: str
    mrr_cents: int = 0         # Monthly recurring revenue
    arr_cents: int = 0         # Annual (computed: mrr * 12)
    asking_price_cents: int = 0
    is_for_sale: bool = False
    categories: list[Category] = []

    @computed_field
    def mrr_dollars(self) -> float:
        return self.mrr_cents / 100

# Evaluation scores (weighted average)
class EvaluationScores(BaseModel):
    market_size: int           # 1-10
    competition: int           # 1-10
    replicability: int         # 1-10
    growth_potential: int      # 1-10
    value_for_money: int       # 1-10

    @computed_field
    def overall(self) -> float:
        return (self.market_size * 0.25 +
                self.competition * 0.20 +
                self.replicability * 0.20 +
                self.growth_potential * 0.25 +
                self.value_for_money * 0.10)
```

## Custom Tools Reference

### save_startup()

Persists discovered startup to database. Converts dollars to cents automatically.

```python
await save_startup(
    slug="acme-saas",
    name="Acme SaaS",
    url="https://acme.com",
    mrr=5000,              # $5,000/month → stored as 500000 cents
    arr=60000,             # $60,000/year
    asking_price=150000,   # $150K asking
    is_for_sale=True,
    categories=["saas", "ai"]
)
```

### evaluate_startup()

Records evaluation with 5-criteria scoring.

```python
await evaluate_startup(
    slug="acme-saas",
    market_size=8,
    competition=6,
    replicability=7,
    growth_potential=9,
    value_for_money=8,
    recommendation="acquire",
    confidence=0.85,
    notes="Strong growth, reasonable multiple"
)
```

### get_opportunities()

Queries startups marked for sale.

```python
opportunities = await get_opportunities(min_arr=50000)
# Returns: [{"slug": "...", "name": "...", "arr_cents": ...}, ...]
```

### calculate_deal_score()

Analyzes acquisition metrics.

```python
score = calculate_deal_score(
    arr=60000,
    asking_price=150000,
    growth_rate=0.15
)
# Returns: {"arr_multiple": 2.5, "payback_months": 30, "assessment": "fair"}
```

## Database Schema

```sql
CREATE TABLE startups (
    id INTEGER PRIMARY KEY,
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    url TEXT,
    revenue_30d_cents INTEGER DEFAULT 0,
    mrr_cents INTEGER DEFAULT 0,
    arr_cents INTEGER DEFAULT 0,
    asking_price_cents INTEGER DEFAULT 0,
    is_for_sale BOOLEAN DEFAULT 0,
    categories TEXT,           -- JSON array
    pricing_tiers TEXT,        -- JSON array
    business_info TEXT,        -- JSON object
    evaluation TEXT,           -- JSON object
    scraped_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX idx_slug ON startups(slug);
CREATE INDEX idx_for_sale ON startups(is_for_sale);
```

## Quick Start

### 1. Environment Setup

```bash
cd /Users/sgerman/Code/trustmrr
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 2. Configure Environment

Create `.env.local`:

```bash
ANTHROPIC_API_KEY=sk-ant-...
LOCAL_DEV=1
EXA_API_KEY=...  # For web search
```

### 3. Start Local Server

```bash
agentcore dev
# Server starts on 0.0.0.0:8080
```

### 4. Test Invoke

```bash
# In another terminal
agentcore invoke --dev "What startups are on trustmrr.com/leaderboard?"
```

## End-to-End: Processing 100 Startups

### Step 1: Scrape Leaderboard

```bash
agentcore invoke --dev "
Scrape the TrustMRR leaderboard at https://trustmrr.com/leaderboard.
Extract the top 100 startups with their:
- Name and slug
- MRR (monthly recurring revenue)
- Categories
- Whether they're for sale
- Asking price if listed

Save each startup to the database using save_startup().
Process in batches of 10 to respect rate limits.
"
```

### Step 2: Evaluate Opportunities

```bash
agentcore invoke --dev "
Evaluate all startups in the database.
For each startup, score on 5 criteria (1-10):
1. Market size - How big is the addressable market?
2. Competition - How crowded is the space? (higher = less competition)
3. Replicability - How easy to build a competitor?
4. Growth potential - What's the growth trajectory?
5. Value for money - Is the asking price reasonable?

Recommend one of: REPLICATE, IMPROVE, PIVOT, ACQUIRE, or PASS.
Use evaluate_startup() to save each evaluation.
"
```

### Step 3: Find Acquisition Targets

```bash
agentcore invoke --dev "
Find the best acquisition opportunities:
1. Use get_opportunities(min_arr=50000) to get startups for sale
2. For each, use calculate_deal_score() to analyze the deal
3. Rank by: ARR multiple < 3x, growth rate > 10%, replicability < 5

Return top 5 recommendations with reasoning.
"
```

### Step 4: Generate Report

```bash
agentcore invoke --dev "
Generate a summary report:
- Total startups discovered
- Breakdown by category
- Top 10 by MRR
- Top 5 acquisition targets with deal scores
- Recommended actions for each category
"
```

## Rate Limiting

| API      | Limit      | Usage                     |
| -------- | ---------- | ------------------------- |
| Exa.ai   | 10 req/min | Web search, page crawling |
| TrustMRR | 30 req/min | Direct page scraping      |

Rate limiters are automatically applied:

```python
from utils.rate_limiter import exa_limiter, trustmrr_limiter

async with exa_limiter:
    # Exa.ai call

async with trustmrr_limiter:
    # TrustMRR scrape
```

## Testing

```bash
# Run all 12 tests
python -m pytest test/test_main.py -v

# Test categories:
# - 5 model tests (Pydantic validation)
# - 3 database tests (async SQLite)
# - 2 rate limiter tests
# - 2 configuration tests
```

## Memory Paths

Agent stores context in Bedrock Memory:

| Path                   | Content               |
| ---------------------- | --------------------- |
| `/startups/discovered` | Raw scraped data      |
| `/startups/evaluated`  | Evaluation results    |
| `/startups/watchlist`  | High-priority targets |

## Key Design Decisions

1. **Money in cents** - Avoids floating-point precision issues. Always convert: `dollars * 100 = cents`

2. **String enums** - Categories and recommendations are string enums for JSON serialization and human readability

3. **JSON columns** - Flexible schema for pricing_tiers, business_info, evaluation without migrations

4. **Async everything** - Database and rate limiters are async for non-blocking I/O

5. **Upsert pattern** - `save_startup()` uses INSERT OR REPLACE to handle re-scrapes gracefully

## Troubleshooting

### "Module not found" errors

```bash
# Ensure virtual environment is active
source .venv/bin/activate
pip install -e .
```

### Rate limit exceeded

```bash
# Check rate limiter status in logs
# Wait 60 seconds for rate limit window to reset
# Reduce batch size in prompts
```

### Database locked

```bash
# Only one connection at a time for writes
# Check for zombie processes: ps aux | grep python
# Delete lock file: rm ~/.trustmrr/trustmrr.db-journal
```

### Agent not responding

```bash
# Check agentcore is running
curl http://localhost:8080/health

# Restart server
agentcore dev
```

## Deployment to AWS

```bash
# Deploy to Bedrock
agentcore deploy

# Test deployed agent
agentcore invoke "Test prompt"

# View logs
aws logs tail /aws/agentcore/trustmrr --follow
```

## Project Structure

```text
trustmrr/
├── src/
│   ├── main.py              # Agent entry point, tools, system prompt
│   ├── models/
│   │   └── startup.py       # Pydantic models, enums
│   ├── db/
│   │   ├── connection.py    # Async SQLite connection
│   │   ├── schema.py        # Table definitions
│   │   └── repository.py    # CRUD operations
│   ├── utils/
│   │   └── rate_limiter.py  # API rate limiting
│   └── mcp_client/
│       └── client.py        # Exa.ai MCP integration
├── test/
│   └── test_main.py         # 12 unit tests
├── docs/
│   └── GUIDE.md             # This file
├── pyproject.toml           # Dependencies
└── .env.local               # API keys (gitignored)
```

## Next Steps

1. **Implement Exa.ai integration** - Wire up MCP client for actual web search
2. **Add HTML parsing** - Extract structured data from TrustMRR pages
3. **Build dashboard** - Visualize discovered startups and evaluations
4. **Add notifications** - Alert on new high-value opportunities
5. **Expand to other sources** - MicroAcquire, Flippa, IndieHackers
