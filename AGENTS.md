# TrustMRR AI Agent Instructions

## Mission

Scrape TrustMRR.com to discover startups, evaluate opportunities, and recommend strategic actions (replicate, improve, pivot, or acquire).

## Tech Stack

- **Runtime:** Bedrock AgentCore + Strands (Claude Sonnet 4.5)
- **Web Search:** MCP (ExaAI for web search/crawling)
- **Execution:** Code Interpreter
- **Memory:** STM + LTM
- **Database:** Async SQLite with aiosqlite

## Project Structure

```text
trustmrr/
├── src/
│   ├── main.py              # Agent entry point, tools, system prompt
│   ├── models/startup.py    # Pydantic v2 models, enums
│   ├── db/
│   │   ├── connection.py    # Async SQLite connection
│   │   ├── schema.py        # Table definitions
│   │   └── repository.py    # CRUD operations
│   ├── utils/rate_limiter.py # API rate limiting
│   └── mcp_client/client.py # Exa.ai MCP integration
├── test/test_main.py        # Unit tests
└── docs/GUIDE.md            # Detailed engineering guide
```

## Local Development

```bash
source .venv/bin/activate
agentcore dev                    # Starts server on 0.0.0.0:8080
agentcore invoke --dev "prompt"  # Test in new terminal
```

## Deployment

```bash
agentcore deploy          # Deploy to AWS
agentcore invoke "prompt" # Test deployed
```

## Environment Variables

Store in `.env.local` (gitignored):

- `ANTHROPIC_API_KEY` - Required for Claude access
- `LOCAL_DEV=1` - Enables local mode in `src/model/load.py`
- `EXA_API_KEY` - For web search

## Key Patterns

### Streaming Responses

Agent yields events incrementally:

```python
async for event in agent.stream_async(prompt):
    if "data" in event and isinstance(event["data"], str):
        yield event["data"]
```

### MCP Client

Must use context manager for ExaAI tools:

```python
with mcp_client as client:
    tools = client.list_tools_sync()
```

### Session Management

Always use `context.session_id` for memory and code interpreter sessions.

### Tools

Define with `@tool` decorator in `main.py` before agent initialization.

## Custom Tools

| Tool                     | Purpose                                              |
| ------------------------ | ---------------------------------------------------- |
| `save_startup()`         | Persist startup to database (converts dollars→cents) |
| `evaluate_startup()`     | Record 5-criteria evaluation scores                  |
| `get_opportunities()`    | Query startups marked for sale                       |
| `calculate_deal_score()` | Analyze acquisition metrics                          |

## Data Models

### Categories (12 types)

`ai`, `saas`, `developer-tools`, `ecommerce`, `fintech`, `healthtech`, `edtech`, `marketplace`, `social`, `productivity`, `analytics`, `other`

### Recommendations

`REPLICATE` (build competitor), `IMPROVE` (better version), `PIVOT` (adjacent market), `ACQUIRE` (buy it), `PASS` (skip)

### Money Storage

**Always stored in cents** to avoid floating-point issues:

- `mrr_cents` - Monthly recurring revenue
- `arr_cents` - Annual (computed: mrr × 12)
- `asking_price_cents` - Acquisition price

## Rate Limits

| API      | Limit      |
| -------- | ---------- |
| Exa.ai   | 10 req/min |
| TrustMRR | 30 req/min |

## Evaluation Scoring (Weighted)

| Criteria         | Weight |
| ---------------- | ------ |
| market_size      | 25%    |
| competition      | 20%    |
| replicability    | 20%    |
| growth_potential | 25%    |
| value_for_money  | 10%    |

## Testing

```bash
python -m pytest test/test_main.py -v
```

## Memory Paths

| Path                   | Content               |
| ---------------------- | --------------------- |
| `/startups/discovered` | Raw scraped data      |
| `/startups/evaluated`  | Evaluation results    |
| `/startups/watchlist`  | High-priority targets |

## Troubleshooting

- **Module not found:** Activate venv and run `pip install -e .`
- **Rate limit exceeded:** Wait 60s for window reset
- **Database locked:** Check for zombie processes, delete `.db-journal`
- **Agent not responding:** Check `curl http://localhost:8080/health`
