# Plan: Implement Cache-Aware Scraping with Dual-Model Cost Optimization

Reduce API costs by 90% using Claude Haiku 4.5 for scraping/extraction and Sonnet 4.5 for evaluation/decision-making, with automatic pipeline handoff, intelligent routing, and cache-first strategy (30-90 day trust window).

## Steps

1. **Expose cache tools to agent** in [main.py](../src/main.py#L517-L524) by adding `check_startup_cache`, `get_cache_stats`, and `get_stale_startups` to the tools array (3 lines - these tools are defined but not in the tools list)

2. **Add Haiku model loader** in [model/load.py](../src/model/load.py#L23) by creating `load_haiku_model()` function returning `AnthropicModel(model_id="claude-haiku-4-5-20250929", max_tokens=3000, client_args={"api_key": _get_api_key()})`

3. **Create scraping-specific system prompt** in [main.py](../src/main.py) as `SCRAPING_SYSTEM_PROMPT` constant (after `SYSTEM_PROMPT`) with directive extraction guidance: "You are a data extraction specialist. Extract startup data accurately following schema. ALWAYS check `check_startup_cache()` first. Trust cached data <30 days old. For for-sale startups, refresh if >7 days. Process max 5 at a time (rate limit). Return structured data."

4. **Create dual-agent factory functions** in [main.py](../src/main.py) before `@app.entrypoint`:
   - `create_scraping_agent(mcp_tools, session_manager)` - returns Agent with Haiku model, SCRAPING_SYSTEM_PROMPT, scraping tools
   - `create_evaluation_agent(session_manager)` - returns Agent with Sonnet model, SYSTEM_PROMPT, analysis tools

5. **Partition tools by agent type** in factory functions:
   - Haiku tools: `[save_startup, check_startup_cache, get_cache_stats, get_stale_startups, get_trustmrr_urls, plan_scraping_batch] + mcp_tools`
   - Sonnet tools: `[evaluate_startup, get_opportunities, calculate_deal_score, code_interpreter]`

6. **Implement intelligent request router** in [main.py](../src/main.py#L490) entrypoint with logic:
   - Extract slugs from prompt if evaluating existing startups
   - If slugs found → check cache → if ALL cached → route to Sonnet directly (cache-only evaluation)
   - If prompt contains scrape/extract/crawl/fetch/discover keywords → route to Haiku
   - If prompt contains evaluate/analyze/recommend keywords WITHOUT cached data → route to sequential pipeline
   - Otherwise default to Sonnet for general queries

7. **Build sequential pipeline handler** in [main.py](../src/main.py) as `execute_sequential_pipeline(prompt, haiku_agent, sonnet_agent)` that:
   - Executes Haiku agent scraping first
   - Extracts saved slugs from Haiku response
   - On Haiku error → retry with exponential backoff (3 attempts max)
   - Only after Haiku success → constructs evaluation prompt with slugs
   - Invokes Sonnet agent for evaluation
   - Combines results with cost breakdown

8. **Create batch planning tool** `plan_scraping_batch(slugs: list[str], max_stale_days: int = 30)` in [main.py](../src/main.py) that checks cache, filters by age, returns dict with `to_scrape` (chunks of 5), `cached_fresh`, `cached_stale` arrays

9. **Update rate limiter constants** in [utils/rate_limiter.py](../src/utils/rate_limiter.py#L4) changing `exa_limiter = AsyncLimiter(max_rate=5, time_period=60)` (was 10 req/min)

10. **Add cost tracking tool** `get_cost_metrics()` in [main.py](../src/main.py) that reports: haiku_tokens, sonnet_tokens, haiku_cost ($0.25/MTok input + $1.25/MTok output), sonnet_cost ($3/MTok input + $15/MTok output), cache_hits, api_calls_saved

11. **Update main SYSTEM_PROMPT** in [main.py](../src/main.py#L44-L48) to add cache guidance section: "# Cache Strategy\nTrust cached startup data for 30-90 days. Always check `check_startup_cache()` before scraping. Refresh for-sale startups if >7 days old. You have specialized tools for cache management."

12. **Document dual-model architecture** in [CACHING.md](../docs/CACHING.md#L267) by adding "## Cost Optimization Strategy" section with: model selection matrix, routing logic, cache policy table, pipeline flow diagram, expected cost savings (90% on scraping workloads)

## Model Usage Matrix

### Claude Haiku 4.5 ($0.25/$1.25 per MTok in/out) - Data Extraction

**Use Cases:**

- Scraping TrustMRR leaderboard/directories
- Crawling individual startup pages
- Extracting structured data (name, MRR, pricing, categories)
- Cache verification and staleness checks
- Batch planning and prioritization
- Data validation and transformation
- Database persistence

**Tools:**

- `save_startup`
- `check_startup_cache`
- `get_cache_stats`
- `get_stale_startups`
- `get_trustmrr_urls`
- `plan_scraping_batch`
- Exa.ai MCP tools

### Claude Sonnet 4.5 ($3/$15 per MTok in/out) - Strategic Analysis

**Use Cases:**

- Evaluating startups (5-criteria scoring)
- Strategic recommendations (REPLICATE/IMPROVE/PIVOT/ACQUIRE/PASS)
- Competitive analysis and market sizing
- Deal valuation and metrics
- Complex reasoning about opportunities/risks
- Investment decision-making

**Tools:**

- `evaluate_startup`
- `get_opportunities`
- `calculate_deal_score`
- `code_interpreter`

## Routing Logic

### Route to Haiku Agent

**Conditions:**

- Prompt contains: scrape, extract, crawl, fetch, discover, save, collect, gather
- No cached data available for target startups

**Example prompts:**

- "Scrape top 50 startups from TrustMRR"
- "Extract data for startup-xyz"
- "Discover new AI SaaS startups"

### Route to Sonnet Agent (Direct)

**Conditions:**

- Prompt contains: evaluate, analyze, recommend, score, compare, decide
- AND all mentioned startups are already cached (cache-only evaluation)
- General questions about strategy, analysis, recommendations

**Example prompts:**

- "Evaluate rezi" (if rezi is cached)
- "Compare the top 5 startups and recommend which to acquire"
- "What's the best strategy for entering the AI market?"

### Route to Sequential Pipeline (Haiku→Sonnet)

**Conditions:**

- Mixed intent: "scrape and evaluate"
- Evaluation request but data not cached (needs scraping first)

**Pipeline flow:**

1. Haiku scrapes → saves to DB → extracts slugs
2. Sonnet evaluates from DB → generates recommendations
3. Combined response with cost breakdown

**Example prompts:**

- "Scrape and evaluate top 10 AI startups"
- "Find startups in fintech category and recommend acquisitions"
- "Discover new SaaS companies and score them"

### Error Handling

**Haiku scraping failure:**

- Exponential backoff retry: 1s, 2s, 4s (up to 3 attempts)
- If all retries fail → return error to user
- Do NOT invoke Sonnet on failure

**Partial success:**

- Example: 5/10 startups scraped successfully
- Wait for full retry completion before Sonnet handoff
- Ensure data consistency before evaluation

## Cache Policy

### Freshness Guidelines

| Data Type             | Trust Window | Refresh Priority |
| --------------------- | ------------ | ---------------- |
| General startup data  | 30-90 days   | Low              |
| For-sale startups     | 7 days       | High             |
| MRR/revenue metrics   | 30 days      | Medium           |
| Categories/tech stack | 90 days      | Low              |

### Cache-First Workflow

1. **Check cache** via `check_startup_cache(slugs)`
2. **Filter by age:**
   - Cached <30 days → use cached data (no scraping)
   - Cached 30-90 days → use cached, optionally refresh
   - Cached >90 days → refresh required
   - Not cached → scrape required
3. **Prioritize refreshes:**
   - Uncached (must scrape)
   - For-sale + stale (high value)
   - Regular startups + very stale (>90 days)

### Batch Processing

- **Batch size:** 5 startups per batch (Exa rate limit: 5 req/min)
- **Processing order:** Uncached → Stale for-sale → Stale regular
- **Rate limiting:** Automatic via `exa_limiter` (5 req/min)

## Cost Savings Analysis

### Before Optimization (All Sonnet)

- 100 startups scraped: ~500K tokens × $3/MTok = **$1.50**
- 100 startups evaluated: ~800K tokens × $3/MTok = **$2.40**
- **Total: $3.90 per 100 startups**

### After Optimization (Haiku + Sonnet + Cache)

- 100 startups cached check: ~5K tokens × $0.25/MTok = **$0.001**
- 20 startups scraped (Haiku): ~100K tokens × $0.25/MTok = **$0.025**
- 20 startups evaluated (Sonnet): ~160K tokens × $3/MTok = **$0.48**
- **Total: ~$0.51 per 100 startups (87% savings)**

### Key Optimizations

1. **Cache hits** (80%): Zero scraping cost
2. **Haiku for scraping** (20%): 12x cheaper than Sonnet
3. **Targeted evaluation**: Only evaluate new/stale data
4. **Batch processing**: Minimize API overhead

## Implementation Checklist

- [ ] Step 1: Expose cache tools to agent (main.py)
- [ ] Step 2: Add load_haiku_model() (model/load.py)
- [ ] Step 3: Create SCRAPING_SYSTEM_PROMPT (main.py)
- [ ] Step 4: Create agent factory functions (main.py)
- [ ] Step 5: Partition tools by agent type (main.py)
- [ ] Step 6: Implement intelligent router (main.py)
- [ ] Step 7: Build sequential pipeline handler (main.py)
- [ ] Step 8: Create plan_scraping_batch() tool (main.py)
- [ ] Step 9: Update rate limiter to 5 req/min (utils/rate_limiter.py)
- [ ] Step 10: Add get_cost_metrics() tool (main.py)
- [ ] Step 11: Update SYSTEM_PROMPT with cache guidance (main.py)
- [ ] Step 12: Document in CACHING.md

## Testing Strategy

### Unit Tests

1. **Cache tool exposure:** Verify all 3 tools in agent.tools
2. **Model loading:** Test load_haiku_model() returns correct model_id
3. **Router logic:** Test keyword detection and cache-based routing
4. **Batch planning:** Test chunking, staleness filtering, prioritization
5. **Cost tracking:** Verify token counting and cost calculations

### Integration Tests

1. **Cache-only evaluation:** Prompt evaluating cached startup → Sonnet only
2. **Fresh scraping:** Prompt scraping new startups → Haiku only
3. **Full pipeline:** "Scrape and evaluate" → Haiku then Sonnet
4. **Error handling:** Failed scraping → retry logic → no Sonnet invocation
5. **Rate limiting:** Batch of 20 → processed in 4 batches of 5

### Performance Tests

1. **Cost comparison:** 100 startups before vs after optimization
2. **Cache hit rate:** Measure over time (target: >80%)
3. **Response time:** Haiku vs Sonnet scraping speed
4. **API usage:** Verify 5 req/min limit respected

## Further Considerations

### 1. Slug Extraction from Responses

**Problem:** How to reliably extract saved startup slugs from Haiku's text response for Sonnet handoff?

**Options:**

- (A) Parse text with regex pattern matching
- (B) Add return metadata to save_startup tool (include slug in response)
- (C) Query database for recently saved (last 5 minutes, by timestamp)

**Recommendation:** Option B - modify save_startup to return structured data including slug

### 2. Rate Limit Coordination

**Problem:** If pipeline does Haiku scraping (5 Exa calls) then Sonnet evaluation (0 Exa calls), should we track rate limit budget across both agents?

**Options:**

- (A) Shared rate limit pool across both agents
- (B) Independent tracking per agent
- (C) No tracking (rely on Exa's server-side limiting)

**Recommendation:** Option B - independent tracking is simpler, Haiku uses Exa limits, Sonnet doesn't

### 3. Session Memory Sharing

**Problem:** Should Haiku and Sonnet agents share the same session_id for memory continuity, or use separate sessions?

**Options:**

- (A) Shared session_id - both agents access same memory
- (B) Separate sessions - haiku-{id}, sonnet-{id}
- (C) Hybrid - shared memory paths but separate session tracking

**Recommendation:** Option A - shared session for continuity, user sees unified conversation history

## Success Metrics

- **Cost reduction:** 80%+ savings on scraping workloads
- **Cache hit rate:** 70%+ for repeated queries
- **Response time:** <5s for cache-only evaluations
- **Accuracy:** No degradation in data extraction quality (Haiku vs Sonnet)
- **API efficiency:** Zero rate limit violations
- **User experience:** Seamless routing, no visible complexity
