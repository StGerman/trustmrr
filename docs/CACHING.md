# TrustMRR Caching & Cost Optimization

This document describes the caching strategy and dual-model architecture for minimizing API costs while maintaining data freshness.

## Overview

TrustMRR uses a cache-aware, dual-model architecture that reduces API costs by up to 90% through:

1. **Intelligent caching** - Trust cached data for 30-90 days
2. **Model routing** - Use cheaper Haiku for scraping, Sonnet for evaluation
3. **Batch processing** - Optimize API calls with rate-limited batches

## Cost Optimization Strategy

### Model Selection Matrix

| Task Type | Model | Cost (per MTok) | Use Case |
|-----------|-------|-----------------|----------|
| Scraping | Haiku 4.5 | $0.25 in / $1.25 out | Data extraction, crawling, cache ops |
| Evaluation | Sonnet 4.5 | $3 in / $15 out | Strategic analysis, recommendations |

### Cost Comparison

**Before optimization (All Sonnet):**
- 100 startups scraped: ~500K tokens × $3/MTok = **$1.50**
- 100 startups evaluated: ~800K tokens × $3/MTok = **$2.40**
- **Total: $3.90 per 100 startups**

**After optimization (Haiku + Sonnet + Cache):**
- 100 startups cache check: ~5K tokens × $0.25/MTok = **$0.001**
- 20 startups scraped (Haiku): ~100K tokens × $0.25/MTok = **$0.025**
- 20 startups evaluated (Sonnet): ~160K tokens × $3/MTok = **$0.48**
- **Total: ~$0.51 per 100 startups (87% savings)**

## Routing Logic

### Request Classification

The system automatically routes requests to the appropriate agent based on keywords:

```
SCRAPING_KEYWORDS = {scrape, extract, crawl, fetch, discover, save, collect, gather}
EVALUATION_KEYWORDS = {evaluate, analyze, recommend, score, compare, decide, assess}
```

### Routing Decision Tree

```
┌─────────────────────────────────────────────────────────────┐
│                      User Request                           │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
              ┌───────────────────────────────┐
              │   Contains scraping keywords? │
              └───────────────────────────────┘
                    │                 │
                   Yes               No
                    │                 │
                    ▼                 ▼
        ┌───────────────────┐  ┌───────────────────────────┐
        │ Contains eval     │  │ Contains eval keywords?   │
        │ keywords too?     │  └───────────────────────────┘
        └───────────────────┘        │                 │
              │         │           Yes               No
             Yes       No            │                 │
              │         │            ▼                 ▼
              ▼         ▼    ┌─────────────────┐  ┌──────────┐
        ┌──────────┐ ┌────┐ │ All data cached?│  │ General  │
        │ Pipeline │ │Haiku│ └─────────────────┘  │ (Sonnet) │
        │(Haiku→   │ │Only │       │         │    └──────────┘
        │ Sonnet)  │ └────┘      Yes        No
        └──────────┘              │         │
                                  ▼         ▼
                            ┌────────┐ ┌──────────┐
                            │ Sonnet │ │ Pipeline │
                            │ Only   │ │(Haiku→   │
                            └────────┘ │ Sonnet)  │
                                       └──────────┘
```

### Route Examples

| Prompt | Route | Reason |
|--------|-------|--------|
| "Scrape top 50 startups from TrustMRR" | Haiku | Scraping only |
| "Evaluate rezi" (if cached) | Sonnet | Cache hit, evaluation only |
| "Scrape and evaluate AI startups" | Pipeline | Mixed intent |
| "What's the best acquisition strategy?" | General | Strategic question |

## Cache Policy

### Freshness Guidelines

| Data Type | Trust Window | Refresh Priority |
|-----------|--------------|------------------|
| General startup data | 30-90 days | Low |
| For-sale startups | 7 days | High |
| MRR/revenue metrics | 30 days | Medium |
| Categories/tech stack | 90 days | Low |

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

## Pipeline Architecture

### Sequential Pipeline Flow

```
┌────────────────────────────────────────────────────────────────┐
│                    User: "Scrape and evaluate"                  │
└────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌────────────────────────────────────────────────────────────────┐
│  Stage 1: Haiku Agent (Scraping)                               │
│  ─────────────────────────────                                 │
│  • Check cache → plan_scraping_batch()                         │
│  • Scrape new/stale startups (5 per batch)                     │
│  • Save to database via save_startup()                         │
│  • Return list of saved slugs                                  │
│                                                                │
│  Retry Logic: 3 attempts with exponential backoff (1s, 2s, 4s) │
└────────────────────────────────────────────────────────────────┘
                                │
                        Success │ (slugs extracted)
                                │
                                ▼
┌────────────────────────────────────────────────────────────────┐
│  Stage 2: Sonnet Agent (Evaluation)                            │
│  ──────────────────────────────                                │
│  • Receive saved slugs from Stage 1                            │
│  • Check cache for startup data                                │
│  • Evaluate using 5-criteria scoring                           │
│  • Generate recommendations (REPLICATE/IMPROVE/PIVOT/ACQUIRE)  │
│  • Save evaluations via evaluate_startup()                     │
└────────────────────────────────────────────────────────────────┘
                                │
                                ▼
┌────────────────────────────────────────────────────────────────┐
│                    Combined Response                            │
│                    + Cost Breakdown                             │
└────────────────────────────────────────────────────────────────┘
```

### Error Handling

- **Haiku scraping failure**: Exponential backoff retry (1s, 2s, 4s up to 3 attempts)
- **All retries fail**: Return error, do NOT invoke Sonnet
- **Partial success**: Complete retries first, then handoff with whatever succeeded

## Batch Processing

### Rate Limits

| API | Limit | Enforced By |
|-----|-------|-------------|
| Exa.ai | 5 req/min | `exa_limiter` |
| TrustMRR | 30 req/min | `trustmrr_limiter` |

### Batch Strategy

1. **Batch size**: 5 startups per batch (matches Exa rate limit)
2. **Processing order**: Uncached → Stale for-sale → Stale regular
3. **Rate limiting**: Automatic via `AsyncLimiter`

### Using plan_scraping_batch()

```python
# Input: list of slugs to potentially scrape
result = await plan_scraping_batch(
    slugs=["startup-a", "startup-b", "startup-c", ...],
    max_stale_days=30
)

# Output structure:
{
    "to_scrape_batches": [["slug1", "slug2", ...], ...],  # Chunked by 5
    "total_to_scrape": 15,
    "cached_fresh": [{"slug": "...", "name": "...", ...}],
    "cached_stale": ["stale-slug-1", "stale-slug-2"],
    "summary": "8 fresh (skip), 3 stale (refresh), 4 new (scrape)",
    "batch_count": 3,
    "rate_limit_note": "Process 1 batch every 60 seconds"
}
```

## Tools by Agent

### Haiku Agent (Scraping)

| Tool | Purpose |
|------|---------|
| `save_startup` | Persist extracted data |
| `check_startup_cache` | Verify cache before scraping |
| `get_cache_stats` | Database health check |
| `get_stale_startups` | Find refresh targets |
| `get_trustmrr_urls` | URL patterns for scraping |
| `plan_scraping_batch` | Batch optimization |
| Exa.ai MCP tools | Web search/crawl |

### Sonnet Agent (Evaluation)

| Tool | Purpose |
|------|---------|
| `evaluate_startup` | Record evaluation scores |
| `get_opportunities` | Query for-sale startups |
| `calculate_deal_score` | Acquisition metrics |
| `check_startup_cache` | Retrieve cached data |
| `get_cache_stats` | Database overview |
| `get_cost_metrics` | Session cost tracking |
| `code_interpreter` | Data analysis |

## Cost Tracking

### get_cost_metrics() Output

```json
{
    "haiku_input_tokens": 50000,
    "haiku_output_tokens": 15000,
    "sonnet_input_tokens": 30000,
    "sonnet_output_tokens": 10000,
    "haiku_cost_usd": 0.03125,
    "sonnet_cost_usd": 0.24,
    "total_cost_usd": 0.27125,
    "cache_hits": 45,
    "api_calls_saved": 45,
    "estimated_all_sonnet_cost_usd": 0.945,
    "savings_percentage": 71.3,
    "session_duration_seconds": 120.5
}
```

## Success Metrics

| Metric | Target | Description |
|--------|--------|-------------|
| Cost reduction | 80%+ | Savings on scraping workloads |
| Cache hit rate | 70%+ | For repeated queries |
| Response time | <5s | For cache-only evaluations |
| Accuracy | No degradation | Haiku extraction quality |
| API efficiency | Zero violations | Rate limit compliance |

## Troubleshooting

### "Rate limit exceeded"

- Wait 60 seconds for window reset
- Check `get_cache_stats()` to verify batch sizes

### "Cache miss for all startups"

- Expected on first run
- Subsequent requests will benefit from cache

### "Haiku extraction quality issues"

- Check SCRAPING_SYSTEM_PROMPT for schema compliance
- Verify MCP tools are available

### "Pipeline stuck on Stage 1"

- Check Exa.ai API status
- Verify rate limiter configuration
- Review retry logs for error details
