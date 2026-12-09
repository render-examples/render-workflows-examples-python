# OpenAI Agent Loop as a Durable Flow

A customer support agent built on the OpenAI Responses API with the plain `openai` package and Render Workflows **Flows** + **Steps** (`@app.flow` + `ctx.step`). Every model call and every tool call runs as its own checkpointed step inside the flow, so retries and crash replays never re-run earlier rounds or repeat side effects.

> **Flow vs. Task agent pattern:** Use a **Flow** (`openai-agent`) when you control the agent loop and want every LLM call and tool call checkpointed and replayable. Use a **Task** ([`openai-agents-sdk`](../openai-agents-sdk/), [`claude-agent-sdk`](../claude-agent-sdk/)) when an external agent framework owns the loop and you want to fan out one isolated task run per ticket.

## What it shows

- **Durable agent loop in `@app.flow`**: `agent_turn` and `multi_turn_conversation` checkpoint every `call_llm_with_tools` round and every tool execution via `await ctx.step(...)`
- **No nested flows**: both flows share `_run_agent_turn(ctx, ...)` with deterministic step prefixes (`turn_1_llm_round_1`, `turn_1_tool_1_1_get_order_status`)
- **Per-step retry policies**: `call_llm_with_tools` (`API_RETRY`) and read-only tools (`TOOL_RETRY`) retry transient failures; `process_refund` stays at 0 retries and passes an explicit business idempotency key (`refund:<order_id>`). The example uses an in-process dictionary for demonstration; in production, back side-effect idempotency with a database unique constraint or payment-provider `Idempotency-Key` header (see [`idempotent-side-effects`](../idempotent-side-effects/)).
- **Catchable `StepError` handling**: tool failures after retry exhaustion are returned to the model as tool errors instead of crashing the whole conversation
- **Permanent error filtering**: OpenAI 400/401/403/404/422 errors return as results rather than raising so retries aren't wasted

## Flow structure

```
multi_turn_conversation (@app.flow)
  └── for each user message:
        ├── ctx.step("turn_N_llm_round_R", call_llm_with_tools, retry=API_RETRY)
        └── for each requested tool call:
              ├── ctx.step("turn_N_tool_R_I_get_order_status", ..., retry=TOOL_RETRY)
              ├── ctx.step("turn_N_tool_R_I_search_knowledge_base", ..., retry=TOOL_RETRY)
              └── ctx.step("turn_N_tool_R_I_process_refund", ..., idempotency_key="refund:<order_id>")
```

## Run locally

### Prerequisites
- Python 3.11+
- [Render CLI](https://render.com/docs/cli) (v2.42.0+ for local durable flows)
- An [OpenAI API key](https://platform.openai.com/api-keys)

### Setup and run

```bash
cd openai-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit .env and set OPENAI_API_KEY. OPENAI_MODEL defaults to gpt-6.2-sol.
render workflows dev -- python main.py
```

In another terminal, list registered flows and run a single turn or multi-turn conversation:

```bash
render workflows flows list --local

# Single turn
render workflows tasks runs start agent_turn --local \
  --input='["What is the status of order ORD-001?", []]'

# Multi-turn conversation (*messages passed as a JSON array)
render workflows tasks runs start multi_turn_conversation --local \
  --input='["What is your return policy?", "What is the status of order ORD-001?", "Can you process a refund for ORD-002? It arrived damaged."]'
```

## Deploy to Render

Create a new **Workflow** service on Render:

- **Root Directory:** `openai-agent`
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `python main.py`
- **Environment Variables:**
  - `OPENAI_API_KEY`: your OpenAI API key
  - `OPENAI_MODEL` (optional): any model supporting function tools in the Responses API (default `gpt-6.2-sol`)

## Trigger via SDK

Once deployed, run the flows with `run_flow` (or `start_flow`):

```python
from render import Render
from render.client.errors import FlowRunError

render = Render()  # reads RENDER_API_KEY

try:
    run = render.workflows.run_flow(
        "openai-agent-workflows/multi_turn_conversation",
        [
            "What is your return policy?",
            "What is the status of order ORD-001?",
            "Can you process a refund for ORD-002? It arrived damaged.",
        ],
    )
except FlowRunError as error:
    raise SystemExit(f"Flow failed: {error}") from error

for turn in run.results[0]["turns"]:
    print(f"User: {turn['user']}")
    print(f"Agent: {turn['assistant']}")
    print(f"Tools used: {[t['tool'] for t in turn['tool_calls']]}\n")
```
