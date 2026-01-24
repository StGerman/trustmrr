# TrustMRR Startup Analyzer

An intelligent agent that scrapes [TrustMRR.com](https://trustmrr.com) to discover new startups and provides strategic analysis on each opportunity.

## Business Goal

This agent autonomously:

1. **Discovers** new startups listed on TrustMRR
2. **Evaluates** each startup idea as good or bad with detailed reasoning
3. **Recommends** strategic actions:
   - Should we **replicate directly**?
   - Should we **build with improvements**?
   - Should we **pivot and build differently**?
   - Should we **acquire**?

The goal is to automate startup opportunity assessment and provide actionable insights for strategic decision-making.

---

## Layout

There are two directories generated, `src/` and `test/`. At the root, there is a `.gitignore` file, a `.bedrock_agentcore.yaml` file
which is used for other `agentcore` commands like `deploy`, `dev`, and `invoke`.

## src/

The main entrypoint to your app is defined in `src/main.py`. Using the AgentCore SDK `@app.entrypoint` decorator, this file defines a Starlette ASGI app with the chosen Agent framework SDK
running within.

`src/mcp_client/client.py` implements an MCP client using the library from your chosen Agent framework SDK.

`src/model/load.py` instantiates your chosen model provider.

## test/

Tests are not defined by default. Add your own pytest definitions here.

## Developing Locally

If installation was successful, a virtual environment is already created with dependencies installed.

Run `source .venv/bin/activate` before developing.

`agentcore dev` will start a local server on 0.0.0.0:8080.

In a new terminal, you can invoke that server with:

`agentcore invoke --dev "What can you do"`

## Deployment

If you want to customize your project, you can first run `agentcore configure` before deploying. Otherwise, the default project settings
will work out of the box.

After providing credentials, `agentcore deploy` will deploy your project into Amazon Bedrock AgentCore.

Use `agentcore invoke` to invoke your deployed agent.
