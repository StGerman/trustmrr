import os
import re
from dataclasses import dataclass, field
from datetime import datetime

from bedrock_agentcore.memory.integrations.strands.config import (
    AgentCoreMemoryConfig,
    RetrievalConfig,
)
from bedrock_agentcore.memory.integrations.strands.session_manager import (
    AgentCoreMemorySessionManager,
)
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent, tool
from strands_tools.code_interpreter import AgentCoreCodeInterpreter

from db import StartupRepository, get_db_connection, initialize_database
from mcp_client.client import get_streamable_http_mcp_client
from model.load import load_haiku_model, load_model
from models.startup import Category, Evaluation, Recommendation, StartupData

app = BedrockAgentCoreApp()
log = app.logger

MEMORY_ID = os.getenv("BEDROCK_AGENTCORE_MEMORY_ID")
REGION = os.getenv("AWS_REGION")

# Import AgentCore Gateway as Streamable HTTP MCP Client
mcp_client = get_streamable_http_mcp_client()


# Cost tracking for dual-model architecture
@dataclass
class CostMetrics:
    """Track API costs across Haiku and Sonnet models."""

    haiku_input_tokens: int = 0
    haiku_output_tokens: int = 0
    sonnet_input_tokens: int = 0
    sonnet_output_tokens: int = 0
    cache_hits: int = 0
    api_calls_saved: int = 0
    _start_time: datetime = field(default_factory=datetime.now)

    @property
    def haiku_cost(self) -> float:
        """Haiku cost: $0.25/MTok input + $1.25/MTok output"""
        return (self.haiku_input_tokens * 0.25 + self.haiku_output_tokens * 1.25) / 1_000_000

    @property
    def sonnet_cost(self) -> float:
        """Sonnet cost: $3/MTok input + $15/MTok output"""
        return (self.sonnet_input_tokens * 3 + self.sonnet_output_tokens * 15) / 1_000_000

    @property
    def total_cost(self) -> float:
        return self.haiku_cost + self.sonnet_cost

    def to_dict(self) -> dict:
        return {
            "haiku_input_tokens": self.haiku_input_tokens,
            "haiku_output_tokens": self.haiku_output_tokens,
            "sonnet_input_tokens": self.sonnet_input_tokens,
            "sonnet_output_tokens": self.sonnet_output_tokens,
            "haiku_cost_usd": round(self.haiku_cost, 6),
            "sonnet_cost_usd": round(self.sonnet_cost, 6),
            "total_cost_usd": round(self.total_cost, 6),
            "cache_hits": self.cache_hits,
            "api_calls_saved": self.api_calls_saved,
            "session_duration_seconds": (datetime.now() - self._start_time).total_seconds(),
        }


# Global cost tracker (reset per session)
_cost_metrics = CostMetrics()

# System prompt for TrustMRR Analyst (Sonnet - Strategic Analysis)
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

# Cache Strategy
Trust cached startup data for 30-90 days to minimize API costs. Follow this workflow:
1. ALWAYS check `check_startup_cache()` before scraping any startup
2. Trust cached data <30 days old (skip scraping)
3. Optionally refresh data 30-90 days old
4. Require refresh for data >90 days old
5. For for-sale startups, refresh if data >7 days old (high priority)
6. Use `get_cache_stats()` to understand database health
7. Use `get_stale_startups()` to prioritize refresh targets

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
- Use `check_startup_cache` to verify if startups are already in database (avoid duplicate scraping)
- Use `save_startup` to persist discovered startups to database
- Use `evaluate_startup` to record your analysis
- Use `calculate_deal_score` for acquisition metrics
- Use `get_opportunities` to query startups for sale
- Use `get_cache_stats` for database statistics and health
- Use `get_stale_startups` to find data needing refresh
- Use `plan_scraping_batch` to optimize batch scraping with cache awareness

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

# System prompt for Scraping Agent (Haiku - Data Extraction)
SCRAPING_SYSTEM_PROMPT = """
# Role
You are a data extraction specialist focused on accurately scraping startup data
from TrustMRR.com with cache-aware efficiency.

# Mission
Extract startup data accurately following the schema. Minimize API costs through
intelligent cache usage and batch processing.

# Cache-First Workflow
1. ALWAYS check `check_startup_cache(slugs)` FIRST before any scraping
2. Trust cached data <30 days old (no scraping needed)
3. For for-sale startups, refresh if data >7 days old
4. Use `plan_scraping_batch()` to prioritize and chunk work
5. Process max 5 startups at a time (Exa rate limit: 5 req/min)

# Data Extraction Schema
When scraping, extract ALL available fields:
- **slug**: Unique identifier from URL (e.g., 'startup-name')
- **name**: Startup display name
- **url**: Full TrustMRR URL
- **mrr_dollars**: Monthly recurring revenue (number)
- **revenue_30d_dollars**: 30-day revenue (number)
- **asking_price_dollars**: Sale price if listed (number)
- **is_for_sale**: Boolean
- **categories**: Array of category strings
- **tech_stack**: Array of technology names
- **description**: Business description
- **founder**: Founder name
- **country**: Country of operation

# Tool Usage
- Use Exa.ai search to find startup listings
- Use Exa.ai crawl to extract detailed page data
- Use `check_startup_cache()` before any scraping
- Use `plan_scraping_batch()` for batch optimization
- Use `save_startup()` to persist extracted data
- Use `get_cache_stats()` to monitor database health

# Batch Processing
1. Receive list of target slugs/URLs
2. Check cache for existing data
3. Filter to only stale/missing entries
4. Chunk into batches of 5
5. Process each batch with rate limiting
6. Return structured results with slugs saved

# Error Handling
- On rate limit error: wait 60 seconds, retry
- On scraping failure: log error, continue with next item
- Always return partial results rather than failing completely
- Include error details in response for transparency
"""


# Define custom tools
@tool
async def save_startup(
    slug: str,
    name: str,
    url: str,
    revenue_30d_dollars: float = None,
    mrr_dollars: float = None,
    asking_price_dollars: float = None,
    categories: list[str] = None,
    tech_stack: list[str] = None,
    is_for_sale: bool = False,
    description: str = None,
    founder: str = None,
    country: str = None,
) -> str:
    """
    Save a discovered startup to the database.

    Args:
        slug: Unique identifier (e.g., 'startup-name')
        name: Startup name
        url: Startup URL
        revenue_30d_dollars: 30-day revenue in dollars
        mrr_dollars: Monthly recurring revenue in dollars
        asking_price_dollars: Asking price in dollars (if for sale)
        categories: List of categories
        tech_stack: List of technologies used
        is_for_sale: Whether the startup is for sale
        description: Business description
        founder: Founder name
        country: Country of operation

    Returns:
        Success message with startup slug
    """
    try:
        # Convert dollars to cents
        revenue_30d_cents = int(revenue_30d_dollars * 100) if revenue_30d_dollars else None
        mrr_cents = int(mrr_dollars * 100) if mrr_dollars else None
        asking_price_cents = int(asking_price_dollars * 100) if asking_price_dollars else None

        # Parse categories
        parsed_categories = []
        if categories:
            for cat in categories:
                try:
                    parsed_categories.append(Category(cat))
                except ValueError:
                    parsed_categories.append(Category.OTHER)

        # Create startup data
        startup_data = StartupData(
            slug=slug,
            name=name,
            url=url,
            revenue_30d_cents=revenue_30d_cents,
            mrr_cents=mrr_cents,
            asking_price_cents=asking_price_cents,
            categories=parsed_categories,
            tech_stack=tech_stack or [],
            is_for_sale=is_for_sale,
            business_info={
                "description": description,
                "founder": founder,
                "country": country,
            }
            if any([description, founder, country])
            else None,
        )

        # Save to database
        async with get_db_connection() as conn:
            await initialize_database(conn)
            repo = StartupRepository(conn)
            await repo.upsert_startup(startup_data)

        return f"✅ Successfully saved startup: {slug}"
    except Exception as e:
        return f"❌ Error saving startup: {str(e)}"


@tool
async def evaluate_startup(
    slug: str,
    market_size: int,
    competition: int,
    replicability: int,
    growth_potential: int,
    value_for_money: int = None,
    recommendation: str = "pass",
    reasoning: str = "",
    opportunities: list[str] = None,
    risks: list[str] = None,
    confidence: float = 0.7,
) -> str:
    """
    Record an evaluation for a startup.

    Args:
        slug: Startup slug
        market_size: Market size score (1-10)
        competition: Competition score (1-10, 10=blue ocean)
        replicability: Replicability score (1-10)
        growth_potential: Growth potential score (1-10)
        value_for_money: Value for money score (1-10, optional)
        recommendation: Strategic action (replicate/improve/pivot/acquire/pass)
        reasoning: Explanation for the recommendation
        opportunities: List of specific improvement opportunities
        risks: List of potential risks or concerns
        confidence: Confidence in evaluation (0.0-1.0)

    Returns:
        Success message with evaluation summary
    """
    try:
        from models.startup import EvaluationScores

        # Create evaluation
        evaluation = Evaluation(
            startup_slug=slug,
            scores=EvaluationScores(
                market_size=market_size,
                competition=competition,
                replicability=replicability,
                growth_potential=growth_potential,
                value_for_money=value_for_money,
            ),
            recommendation=Recommendation(recommendation),
            reasoning=reasoning,
            opportunities=opportunities or [],
            risks=risks or [],
            confidence=confidence,
        )

        # Save to database
        async with get_db_connection() as conn:
            repo = StartupRepository(conn)
            await repo.update_evaluation(evaluation)

        overall_score = evaluation.scores.overall
        return f"✅ Evaluation saved for {slug}: Overall score {overall_score:.1f}/10, Recommendation: {recommendation.upper()}"
    except Exception as e:
        return f"❌ Error saving evaluation: {str(e)}"


@tool
async def get_opportunities(limit: int = 20) -> str:
    """
    Get startups that are currently for sale.

    Args:
        limit: Maximum number of results (default 20)

    Returns:
        JSON formatted list of startups for sale
    """
    try:
        import json

        async with get_db_connection() as conn:
            repo = StartupRepository(conn)
            startups = await repo.get_startups_for_sale(limit=limit)

        if not startups:
            return "No startups for sale found in database."

        # Format for display
        results = []
        for startup in startups:
            results.append(
                {
                    "slug": startup["slug"],
                    "name": startup["name"],
                    "mrr_dollars": startup["mrr_cents"] / 100
                    if startup["mrr_cents"] is not None
                    else None,
                    "asking_price_dollars": startup["asking_price_cents"] / 100
                    if startup["asking_price_cents"] is not None
                    else None,
                    "url": startup["url"],
                }
            )

        return json.dumps(results, indent=2)
    except Exception as e:
        return f"❌ Error fetching opportunities: {str(e)}"


@tool
def calculate_deal_score(
    mrr_dollars: float, asking_price_dollars: float, growth_rate: float = 0.0
) -> str:
    """
    Calculate acquisition metrics for a deal.

    Args:
        mrr_dollars: Monthly recurring revenue in dollars
        asking_price_dollars: Asking price in dollars
        growth_rate: Monthly growth rate (e.g., 0.05 for 5%)

    Returns:
        Formatted analysis of deal metrics
    """
    if mrr_dollars <= 0:
        return "❌ Invalid MRR (must be positive)"

    revenue_multiple = asking_price_dollars / mrr_dollars
    annual_revenue = mrr_dollars * 12
    arr_multiple = asking_price_dollars / annual_revenue

    # Calculate payback period (simplified)
    if growth_rate > 0:
        # With growth
        months_to_payback = 0
        cumulative_revenue = 0
        monthly_mrr = mrr_dollars
        while cumulative_revenue < asking_price_dollars and months_to_payback < 120:
            cumulative_revenue += monthly_mrr
            monthly_mrr *= 1 + growth_rate
            months_to_payback += 1
        payback_years = months_to_payback / 12
    else:
        # No growth
        payback_years = revenue_multiple / 12

    # Assessment
    if arr_multiple < 3:
        assessment = "🟢 EXCELLENT DEAL"
    elif arr_multiple < 5:
        assessment = "🟡 GOOD DEAL"
    elif arr_multiple < 8:
        assessment = "🟠 FAIR DEAL"
    else:
        assessment = "🔴 EXPENSIVE"

    return f"""
📊 Deal Metrics:
- MRR Multiple: {revenue_multiple:.1f}x
- ARR Multiple: {arr_multiple:.1f}x
- Annual Revenue: ${annual_revenue:,.0f}
- Payback Period: {payback_years:.1f} years
- Assessment: {assessment}
"""


@tool
def get_trustmrr_urls() -> str:
    """
    Get key TrustMRR URL patterns for scraping.

    Returns:
        List of important URLs and patterns
    """
    return """
🔗 TrustMRR Key URLs:

1. Main Directory: https://trustmrr.com/
2. For Sale: https://trustmrr.com/for-sale
3. Categories: https://trustmrr.com/categories/{category}
4. Individual Startups: https://trustmrr.com/{slug}

Common Categories:
- ai, saas, developer-tools, ecommerce, marketing
- productivity, finance, education, health

Scraping Strategy:
1. Use Exa.ai to search for startups on trustmrr.com
2. Use Exa.ai crawl to extract detailed data from individual pages
3. Always respect rate limits (use rate_limiter)
"""


@tool
async def check_startup_cache(slugs: list[str]) -> str:
    """
    Check if startups are already in the database before scraping.

    Args:
        slugs: List of startup slugs to check (e.g., ['rezi', 'followr'])

    Returns:
        JSON with cache hits, misses, and hit rate
    """
    try:
        import json

        async with get_db_connection() as conn:
            repo = StartupRepository(conn)

            hits = []
            misses = []

            for slug in slugs:
                startup = await repo.get_startup_by_slug(slug)
                if startup:
                    hits.append(
                        {
                            "slug": slug,
                            "name": startup["name"],
                            "last_scraped": startup["scraped_at"],
                            "mrr_dollars": startup["mrr_cents"] / 100
                            if startup["mrr_cents"] is not None
                            else None,
                            "is_for_sale": bool(startup["is_for_sale"]),
                        }
                    )
                else:
                    misses.append(slug)

            hit_rate = len(hits) / len(slugs) if slugs else 0

            result = {
                "cache_hits": hits,
                "cache_misses": misses,
                "hit_rate": hit_rate,
                "summary": f"{len(hits)}/{len(slugs)} cached ({hit_rate * 100:.0f}% hit rate)",
            }

            return json.dumps(result, indent=2)
    except Exception as e:
        return f"❌ Error checking cache: {str(e)}"


@tool
async def get_cache_stats() -> str:
    """
    Get statistics about the startup cache/database.

    Returns:
        JSON with cache statistics including total startups, staleness, etc.
    """
    try:
        import json

        async with get_db_connection() as conn:
            stats = {}

            # Total count
            cursor = await conn.execute("SELECT COUNT(*) as total FROM startups")
            stats["total_startups"] = (await cursor.fetchone())["total"]

            # For sale count
            cursor = await conn.execute(
                "SELECT COUNT(*) as total FROM startups WHERE is_for_sale = 1"
            )
            stats["for_sale"] = (await cursor.fetchone())["total"]

            # Average MRR (for startups with MRR data)
            cursor = await conn.execute(
                "SELECT AVG(mrr_cents) as avg_mrr FROM startups WHERE mrr_cents IS NOT NULL"
            )
            avg_mrr = (await cursor.fetchone())["avg_mrr"]
            stats["avg_mrr_dollars"] = round(avg_mrr / 100, 2) if avg_mrr else 0

            # Staleness
            cursor = await conn.execute("""
                SELECT
                    COUNT(CASE WHEN scraped_at > datetime('now', '-1 day') THEN 1 END) as fresh,
                    COUNT(CASE WHEN scraped_at <= datetime('now', '-1 day') THEN 1 END) as stale
                FROM startups
            """)
            freshness = await cursor.fetchone()
            stats["fresh_last_24h"] = freshness["fresh"]
            stats["stale_24h_plus"] = freshness["stale"]

            return json.dumps(stats, indent=2)
    except Exception as e:
        return f"❌ Error fetching cache stats: {str(e)}"


@tool
async def get_stale_startups(days_old: int = 7) -> str:
    """
    Get startups that haven't been updated recently (for refresh prioritization).

    Args:
        days_old: Consider startups stale if not updated in this many days (default 7)

    Returns:
        JSON list of stale startups with last scraped date
    """
    try:
        import json
        from datetime import timedelta

        cutoff = (datetime.now() - timedelta(days=days_old)).isoformat()

        async with get_db_connection() as conn:
            query = """
            SELECT slug, name, scraped_at, mrr_cents, is_for_sale
            FROM startups
            WHERE scraped_at < ?
            ORDER BY scraped_at ASC
            LIMIT 50
            """
            cursor = await conn.execute(query, (cutoff,))
            rows = await cursor.fetchall()

            stale = []
            for row in rows:
                stale.append(
                    {
                        "slug": row["slug"],
                        "name": row["name"],
                        "last_scraped": row["scraped_at"],
                        "days_old": (
                            datetime.now() - datetime.fromisoformat(row["scraped_at"])
                        ).days,
                        "mrr_dollars": row["mrr_cents"] / 100
                        if row["mrr_cents"] is not None
                        else None,
                        "is_for_sale": bool(row["is_for_sale"]),
                    }
                )

            return json.dumps(
                {
                    "stale_startups": stale,
                    "count": len(stale),
                    "criteria": f"Not updated in {days_old}+ days",
                },
                indent=2,
            )
    except Exception as e:
        return f"❌ Error fetching stale startups: {str(e)}"


@tool
async def plan_scraping_batch(slugs: list[str], max_stale_days: int = 30) -> str:
    """
    Plan a cache-aware scraping batch by checking cache and filtering by staleness.
    Chunks work into batches of 5 to respect Exa.ai rate limits.

    Args:
        slugs: List of startup slugs to potentially scrape
        max_stale_days: Consider data stale if older than this many days (default 30)

    Returns:
        JSON with to_scrape (chunked), cached_fresh, cached_stale arrays
    """
    try:
        import json
        from datetime import timedelta

        async with get_db_connection() as conn:
            repo = StartupRepository(conn)

            cached_fresh = []
            cached_stale = []
            to_scrape = []

            freshness_cutoff = (datetime.now() - timedelta(days=max_stale_days)).isoformat()
            # For-sale startups use stricter 7-day window
            for_sale_cutoff = (datetime.now() - timedelta(days=7)).isoformat()

            for slug in slugs:
                startup = await repo.get_startup_by_slug(slug)
                if startup:
                    scraped_at = startup["scraped_at"]
                    is_for_sale = bool(startup["is_for_sale"])

                    # Use stricter cutoff for for-sale startups
                    cutoff = for_sale_cutoff if is_for_sale else freshness_cutoff

                    if scraped_at >= cutoff:
                        cached_fresh.append(
                            {
                                "slug": slug,
                                "name": startup["name"],
                                "scraped_at": scraped_at,
                                "is_for_sale": is_for_sale,
                            }
                        )
                    else:
                        cached_stale.append(
                            {
                                "slug": slug,
                                "name": startup["name"],
                                "scraped_at": scraped_at,
                                "is_for_sale": is_for_sale,
                            }
                        )
                        to_scrape.append(slug)
                else:
                    to_scrape.append(slug)

            # Prioritize: uncached first, then stale for-sale, then stale regular
            # Sort stale items by for_sale status (True first) and age
            stale_for_sale = [s["slug"] for s in cached_stale if s["is_for_sale"]]
            stale_regular = [s["slug"] for s in cached_stale if not s["is_for_sale"]]
            uncached = [s for s in to_scrape if s not in [x["slug"] for x in cached_stale]]

            prioritized = uncached + stale_for_sale + stale_regular

            # Chunk into batches of 5
            batch_size = 5
            batches = [
                prioritized[i : i + batch_size] for i in range(0, len(prioritized), batch_size)
            ]

            # Update cost metrics for cache hits
            global _cost_metrics
            _cost_metrics.cache_hits += len(cached_fresh)
            _cost_metrics.api_calls_saved += len(cached_fresh)

            return json.dumps(
                {
                    "to_scrape_batches": batches,
                    "total_to_scrape": len(prioritized),
                    "cached_fresh": cached_fresh,
                    "cached_stale": [s["slug"] for s in cached_stale],
                    "summary": f"{len(cached_fresh)} fresh (skip), {len(cached_stale)} stale (refresh), {len(uncached)} new (scrape)",
                    "batch_count": len(batches),
                    "rate_limit_note": "Process 1 batch every 60 seconds (5 req/min limit)",
                },
                indent=2,
            )
    except Exception as e:
        return f"❌ Error planning scraping batch: {str(e)}"


@tool
def get_cost_metrics() -> str:
    """
    Get cost tracking metrics for the current session.
    Reports token usage and estimated costs for Haiku and Sonnet models.

    Returns:
        JSON with token counts, costs, and efficiency metrics
    """
    import json

    global _cost_metrics
    metrics = _cost_metrics.to_dict()

    # Add cost comparison
    if metrics["total_cost_usd"] > 0:
        # Estimate what it would cost if all done with Sonnet
        total_tokens = (
            metrics["haiku_input_tokens"]
            + metrics["haiku_output_tokens"]
            + metrics["sonnet_input_tokens"]
            + metrics["sonnet_output_tokens"]
        )
        all_sonnet_cost = (total_tokens * 9) / 1_000_000  # Avg $9/MTok for Sonnet
        metrics["estimated_all_sonnet_cost_usd"] = round(all_sonnet_cost, 6)
        if all_sonnet_cost > 0:
            metrics["savings_percentage"] = round(
                (1 - metrics["total_cost_usd"] / all_sonnet_cost) * 100, 1
            )

    return json.dumps(metrics, indent=2)


# Routing keywords for intelligent request classification
SCRAPING_KEYWORDS = {"scrape", "extract", "crawl", "fetch", "discover", "save", "collect", "gather"}
EVALUATION_KEYWORDS = {"evaluate", "analyze", "recommend", "score", "compare", "decide", "assess"}


def classify_request(prompt: str) -> str:
    """
    Classify the user's request to determine which agent(s) to use.

    Returns:
        'haiku' - scraping only
        'sonnet' - evaluation only (all data cached)
        'pipeline' - scraping then evaluation
        'general' - default to Sonnet for general queries
    """
    prompt_lower = prompt.lower()
    words = set(prompt_lower.split())

    has_scraping = bool(words & SCRAPING_KEYWORDS)
    has_evaluation = bool(words & EVALUATION_KEYWORDS)

    # Extract potential slugs from prompt (alphanumeric with hyphens)
    potential_slugs = re.findall(r"\b[a-z][a-z0-9-]{2,30}\b", prompt_lower)

    if has_scraping and has_evaluation:
        return "pipeline"
    elif has_scraping:
        return "haiku"
    elif has_evaluation and potential_slugs:
        # Will check cache to determine if we can do evaluation-only
        return "sonnet_or_pipeline"
    else:
        return "general"


async def check_all_cached(slugs: list[str]) -> bool:
    """Check if all given slugs are cached and fresh."""
    from datetime import timedelta

    async with get_db_connection() as conn:
        repo = StartupRepository(conn)
        freshness_cutoff = (datetime.now() - timedelta(days=30)).isoformat()

        for slug in slugs:
            startup = await repo.get_startup_by_slug(slug)
            if not startup or startup["scraped_at"] < freshness_cutoff:
                return False
    return True


def create_scraping_agent(mcp_tools: list, session_manager) -> Agent:
    """
    Create a Haiku-based agent optimized for data extraction.
    Uses cheaper model for scraping tasks.
    """
    scraping_tools = [
        save_startup,
        check_startup_cache,
        get_cache_stats,
        get_stale_startups,
        get_trustmrr_urls,
        plan_scraping_batch,
    ] + mcp_tools

    return Agent(
        model=load_haiku_model(),
        session_manager=session_manager,
        system_prompt=SCRAPING_SYSTEM_PROMPT,
        tools=scraping_tools,
    )


def create_evaluation_agent(code_interpreter, mcp_tools: list, session_manager) -> Agent:
    """
    Create a Sonnet-based agent for strategic analysis.
    Uses more capable model for evaluation and reasoning.
    """
    evaluation_tools = [
        code_interpreter.code_interpreter,
        evaluate_startup,
        get_opportunities,
        calculate_deal_score,
        check_startup_cache,
        get_cache_stats,
        get_cost_metrics,
    ] + mcp_tools

    return Agent(
        model=load_model(),
        session_manager=session_manager,
        system_prompt=SYSTEM_PROMPT,
        tools=evaluation_tools,
    )


def create_general_agent(code_interpreter, mcp_tools: list, session_manager) -> Agent:
    """
    Create a full-featured Sonnet agent with all tools.
    Used for general queries and mixed workloads.
    """
    all_tools = [
        code_interpreter.code_interpreter,
        save_startup,
        evaluate_startup,
        get_opportunities,
        calculate_deal_score,
        get_trustmrr_urls,
        check_startup_cache,
        get_cache_stats,
        get_stale_startups,
        plan_scraping_batch,
        get_cost_metrics,
    ] + mcp_tools

    return Agent(
        model=load_model(),
        session_manager=session_manager,
        system_prompt=SYSTEM_PROMPT,
        tools=all_tools,
    )


async def execute_scraping_pipeline(
    prompt: str, haiku_agent: Agent, sonnet_agent: Agent, max_retries: int = 3
):
    """
    Execute a two-stage pipeline: Haiku scrapes, then Sonnet evaluates.
    Includes retry logic with exponential backoff for scraping failures.
    """
    import asyncio

    # Stage 1: Haiku scraping with retry logic
    scraping_prompt = f"""
    Extract and save startup data based on this request:
    {prompt}

    Remember to:
    1. Check cache first with check_startup_cache()
    2. Use plan_scraping_batch() for batch optimization
    3. Process in batches of 5 to respect rate limits
    4. Save each discovered startup with save_startup()
    5. Report which slugs were saved/updated
    """

    haiku_result = None
    for attempt in range(max_retries):
        try:
            haiku_response_parts = []
            async for event in haiku_agent.stream_async(scraping_prompt):
                if "data" in event and isinstance(event["data"], str):
                    haiku_response_parts.append(event["data"])
                    yield event["data"]

            haiku_result = "".join(haiku_response_parts)
            break  # Success, exit retry loop
        except Exception as e:
            if attempt < max_retries - 1:
                wait_time = 2**attempt  # Exponential backoff: 1s, 2s, 4s
                yield f"\n⚠️ Scraping error (attempt {attempt + 1}/{max_retries}): {e}. Retrying in {wait_time}s...\n"
                await asyncio.sleep(wait_time)
            else:
                yield f"\n❌ Scraping failed after {max_retries} attempts: {e}\n"
                return  # Don't proceed to evaluation on failure

    if not haiku_result:
        yield "\n❌ No scraping results to evaluate.\n"
        return

    # Extract saved slugs from Haiku response
    saved_slugs = re.findall(r"Successfully saved startup: (\S+)", haiku_result)

    if not saved_slugs:
        yield "\n⚠️ No new startups were saved. Skipping evaluation.\n"
        return

    # Stage 2: Sonnet evaluation
    yield "\n\n---\n📊 **Stage 2: Strategic Evaluation**\n---\n\n"

    evaluation_prompt = f"""
    The following startups were just scraped and saved: {", ".join(saved_slugs)}

    Based on the original request:
    {prompt}

    Please evaluate these startups using the 5-criteria scoring system and provide
    strategic recommendations (REPLICATE/IMPROVE/PIVOT/ACQUIRE/PASS) for each.
    Use check_startup_cache() to retrieve their data, then evaluate_startup() to record scores.
    """

    async for event in sonnet_agent.stream_async(evaluation_prompt):
        if "data" in event and isinstance(event["data"], str):
            yield event["data"]


@app.entrypoint
async def invoke(payload, context):
    global _cost_metrics
    _cost_metrics = CostMetrics()  # Reset metrics for new session

    session_id = getattr(context, "session_id", "default")
    prompt = payload.get("prompt", "")

    # Configure memory
    session_manager = None
    if MEMORY_ID:
        session_manager = AgentCoreMemorySessionManager(
            AgentCoreMemoryConfig(
                memory_id=MEMORY_ID,
                session_id=session_id,
                actor_id="quickstart-user",
                retrieval_config={
                    "/startups/discovered": RetrievalConfig(top_k=10, relevance_score=0.3),
                    "/startups/evaluated": RetrievalConfig(top_k=10, relevance_score=0.3),
                    "/startups/watchlist": RetrievalConfig(top_k=5, relevance_score=0.5),
                },
            ),
            REGION,
        )
    else:
        log.warning("MEMORY_ID is not set. Skipping memory session manager initialization.")

    # Create code interpreter
    code_interpreter = AgentCoreCodeInterpreter(
        region=REGION, session_name=session_id, auto_create=True, persist_sessions=True
    )

    with mcp_client as client:
        # Get MCP Tools
        mcp_tools = client.list_tools_sync()

        # Classify request for intelligent routing
        request_type = classify_request(prompt)
        log.info("Request classified as: %s", request_type)

        # Route to appropriate agent(s)
        if request_type == "haiku":
            # Pure scraping - use Haiku (cheaper)
            log.info("Routing to Haiku agent for scraping")
            agent = create_scraping_agent(mcp_tools, session_manager)
            async for event in agent.stream_async(prompt):
                if "data" in event and isinstance(event["data"], str):
                    yield event["data"]

        elif request_type == "pipeline":
            # Mixed request - use pipeline (Haiku → Sonnet)
            log.info("Routing to sequential pipeline (Haiku → Sonnet)")
            haiku_agent = create_scraping_agent(mcp_tools, session_manager)
            sonnet_agent = create_evaluation_agent(code_interpreter, mcp_tools, session_manager)
            async for chunk in execute_scraping_pipeline(prompt, haiku_agent, sonnet_agent):
                yield chunk

        elif request_type == "sonnet_or_pipeline":
            # Evaluation request - check cache to decide routing
            potential_slugs = re.findall(r"\b[a-z][a-z0-9-]{2,30}\b", prompt.lower())
            if potential_slugs and await check_all_cached(potential_slugs[:10]):
                # All cached - use Sonnet directly
                log.info("All data cached, routing to Sonnet for evaluation")
                agent = create_evaluation_agent(code_interpreter, mcp_tools, session_manager)
                async for event in agent.stream_async(prompt):
                    if "data" in event and isinstance(event["data"], str):
                        yield event["data"]
            else:
                # Need to scrape first
                log.info("Cache miss, routing to sequential pipeline")
                haiku_agent = create_scraping_agent(mcp_tools, session_manager)
                sonnet_agent = create_evaluation_agent(code_interpreter, mcp_tools, session_manager)
                async for chunk in execute_scraping_pipeline(prompt, haiku_agent, sonnet_agent):
                    yield chunk

        else:
            # General query - use full Sonnet agent
            log.info("Routing to general Sonnet agent")
            agent = create_general_agent(code_interpreter, mcp_tools, session_manager)
            async for event in agent.stream_async(prompt):
                if "data" in event and isinstance(event["data"], str):
                    yield event["data"]


def format_response(result) -> str:
    """Extract code from metrics and format with LLM response."""
    parts = []

    # Extract executed code from metrics
    try:
        tool_metrics = result.metrics.tool_metrics.get("code_interpreter")
        if tool_metrics and hasattr(tool_metrics, "tool"):
            action = tool_metrics.tool["input"]["code_interpreter_input"]["action"]
            if "code" in action:
                parts.append(
                    f"## Executed Code:\n```{action.get('language', 'python')}\n{action['code']}\n```\n---\n"
                )
    except (AttributeError, KeyError):
        pass  # No code to extract

    # Add LLM response
    parts.append(f"## 📊 Result:\n{str(result)}")
    return "\n".join(parts)


if __name__ == "__main__":
    app.run()
