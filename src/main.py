import os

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
from model.load import load_model
from models.startup import Category, Evaluation, Recommendation, StartupData

app = BedrockAgentCoreApp()
log = app.logger

MEMORY_ID = os.getenv("BEDROCK_AGENTCORE_MEMORY_ID")
REGION = os.getenv("AWS_REGION")

# Import AgentCore Gateway as Streamable HTTP MCP Client
mcp_client = get_streamable_http_mcp_client()

# System prompt for TrustMRR Analyst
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
- Use `check_startup_cache` to verify if startups are already in database (avoid duplicate scraping)
- Use `save_startup` to persist discovered startups to database
- Use `evaluate_startup` to record your analysis
- Use `calculate_deal_score` for acquisition metrics
- Use `get_opportunities` to query startups for sale
- Use `get_cache_stats` for database statistics and health
- Use `get_stale_startups` to find data needing refresh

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
        from datetime import datetime, timedelta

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


@app.entrypoint
async def invoke(payload, context):
    session_id = getattr(context, "session_id", "default")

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
        tools = client.list_tools_sync()

        # Create agent
        agent = Agent(
            model=load_model(),
            session_manager=session_manager,
            system_prompt=SYSTEM_PROMPT,
            tools=[
                code_interpreter.code_interpreter,
                save_startup,
                evaluate_startup,
                get_opportunities,
                calculate_deal_score,
                get_trustmrr_urls,
                check_startup_cache,
                get_cache_stats,
                get_stale_startups,
            ]
            + tools,
        )

        # Execute and format response
        stream = agent.stream_async(payload.get("prompt"))

        async for event in stream:
            # Handle Text parts of the response
            if "data" in event and isinstance(event["data"], str):
                yield event["data"]

            # Implement additional handling for other events
            # if "toolUse" in event:
            #   # Process toolUse

            # Handle end of stream
            # if "result" in event:
            #    yield(format_response(event["result"]))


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
