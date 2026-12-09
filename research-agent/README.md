# Research Agent - Render Workflows (Python)

A zero-key flagship starter demonstrating Render Workflows' **Flows + Steps** execution model end to end: checkpointed inline steps (`ctx.step`), bounded durable sleep (`ctx.sleep`), isolated task invocation (`ctx.invoke`), and catchable `StepError` fallback.

`research_agent` is a **Flow** that checkpoints each `ctx.step` and pauses with `ctx.sleep`, while `analyze_sources` is a **Task** called via `ctx.invoke` so it runs on its own isolated compute.

## What it shows

- `@app.flow` (`async def`) with sequential `await ctx.step(...)` calls and per-step `Retry` policies
- `await ctx.sleep("10s")` — durable sleep (supports 5 seconds to 30 days) that suspends the flow and replays recorded steps on wake
- `await ctx.invoke(analyze_sources, ...)` — hands off analysis to a registered `@app.task` on isolated compute with its own retry policy
- Catchable `StepError` (`from render.workflows import StepError`) — if `analyze_sources` exhausts its retries, the flow catches `StepError` and runs a `fallback_analysis` step instead of failing the run
- Deterministic zero-key output with a clear drop-in point to add `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`
- A client script (`client.py`) that works both against `render workflows dev` (`RENDER_USE_LOCAL_DEV=true`) and against a deployed Render workflow (`run_flow`)

## Flow and task

```
research_agent (flow: durable orchestrator)
  ├── step "search_docs"          inline, retries 2×
  ├── ctx.sleep("10s")            durable wait (suspends & replays on wake)
  ├── ctx.invoke(analyze_sources) registered @app.task on isolated compute (retries 1×)
  │     └── on StepError ──▶ step "fallback_analysis" (inline fallback)
  └── step "synthesize"           inline, produces structured brief
```

## Prerequisites

- Python 3.11+
- The [Render CLI](https://render.com/docs/cli), version 2.42.0 or later (required to run flows with `ctx.sleep` and `ctx.invoke` locally)
- No API keys required

## Run locally

1. Install dependencies and start the local dev server:

   ```bash
   pip install -r requirements.txt
   render workflows dev -- python main.py
   ```

2. In another terminal, confirm registration and run the flow:

   ```bash
   render workflows flows list --local
   render workflows tasks list --local
   render workflows tasks runs start research_agent --local --input='["render workflows"]'
   ```

3. Test the `StepError` fallback path by passing `true` as the second argument (`simulate_analysis_failure`):

   ```bash
   render workflows tasks runs start research_agent --local --input='["render workflows", true]'
   ```

   `analyze_sources` raises on both attempts, `ctx.invoke` raises `StepError`, and `research_agent` catches it, runs `fallback_analysis`, and finishes cleanly with `"used_fallback": true`.

4. Or trigger either path from the SDK client (no `RENDER_API_KEY` required locally):

   ```bash
   RENDER_USE_LOCAL_DEV=true python client.py "render workflows"
   RENDER_USE_LOCAL_DEV=true python client.py "render workflows" --simulate-failure
   ```

## Deploy to Render

1. Push this folder to a Git repository Render can access.
2. In the Render Dashboard, click **New > Workflow** and connect the repository.
3. Set these fields:

   | Field | Value |
   |---|---|
   | Language | Python |
   | Root Directory | `research-agent` (the folder that holds `main.py`). Leave it empty if this folder is the repository root. |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `python main.py` |
   | Region | Any |
   | Environment variables | None for zero-key mode (add `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` when upgrading to a live LLM) |

4. Once deployed, trigger a flow run and inspect its recorded steps and attempts with the CLI (2.42.0+):

   ```bash
   render workflows flows list --workflow <workflow-slug>
   render workflows flows runs start <workflow-slug>/research_agent --input='["render workflows"]' -o json
   render workflows flows runs show <flow-run-id> -o json
   render workflows flows runs steps list <flow-run-id>
   render workflows flows runs steps attempts list <flow-run-id> 0
   ```

5. Or run it from `client.py`:

   ```bash
   export RENDER_API_KEY=your-render-api-key
   export WORKFLOW_SLUG=your-workflow-slug   # defaults to research-agent
   python client.py "render workflows"
   ```

## Upgrading to a real LLM

The `synthesize` step returns a deterministic brief by default (`has_model_key` reports whether `OPENAI_API_KEY` or `ANTHROPIC_API_KEY` is set) so you can verify checkpointing, durable sleep, task invocation, and error recovery without external credentials. To use a live model:

1. Add `openai` or `anthropic` to `requirements.txt`.
2. Replace the deterministic summary in `synthesize()` (and optionally `search_docs()` / `analyze_sources()`) with your model/search API call.
3. Keep `synthesize()` inside `ctx.step(...)` with `retry=STEP_RETRY` so replays reuse the recorded model output without re-calling the provider.

## Links

- [Render Workflows](https://render.com/docs/workflows)
- [Defining flows](https://render.com/docs/workflows-defining-flows)
- [Triggering runs](https://render.com/docs/workflows-running)
- [Local development](https://render.com/docs/workflows-local-development)
- [Workflows SDK for Python](https://render.com/docs/workflows-sdk-python)
