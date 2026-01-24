# TrustMRR AI Agent Instructions

## Mission
Scrape TrustMRR.com to discover startups, evaluate opportunities, and recommend strategic actions (replicate, improve, pivot, or acquire).

## Tech Stack
Bedrock AgentCore + Strands (Claude Sonnet 4.5) + MCP (ExaAI for web search/crawling) + Code Interpreter + Memory (STM+LTM)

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

## Key Patterns

**Streaming responses** - Agent yields events incrementally:
```python
async for event in agent.stream_async(prompt):
    if "data" in event and isinstance(event["data"], str):
        yield event["data"]
```

**MCP client** - Must use context manager for ExaAI tools:
```python
with mcp_client as client:
    tools = client.list_tools_sync()
```

**Session management** - Always use `context.session_id` for memory and code interpreter sessions

**Tools** - Define with `@tool` decorator in `main.py` before agent initialization
