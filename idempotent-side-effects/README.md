# Idempotent Side Effects on Render Workflows

Retry an LLM call or recover from a mid-step crash without repeating a paid side effect: a durable refund **Flow** (`@app.flow` + `ctx.step`) drafts its decision with OpenAI, then issues a refund credit in Postgres exactly once, even when `issue_credit` fails right after writing and retries.

## What it shows

- **Why checkpointing alone isn't enough**: Flows checkpoint completed steps (at-least-once semantics), so a failure or crash between writing to Postgres and recording step completion still causes `issue_credit` to run again
- **Separate checkpointed steps (`ctx.step`)**: `draft_refund` and `issue_credit` have independent retry policies, so retrying `issue_credit` never re-runs the completed LLM step
- **Business-derived idempotency key**: `sha256("<account>:refund:<order>")` stays identical across step retries, crash replays, and duplicate flow runs
- **Postgres `INSERT ... ON CONFLICT DO NOTHING`** keyed by `idempotency_key`, recording `flow_run_id`
- **A demo failure switch (`fail_after_credit=true`)** that fails right after committing the credit so you can watch the retry find the existing row and skip double-crediting
- **Flow-run idempotency key** on `run_flow` / `start_flow` when another service triggers the flow

## Flow structure

```
handle_refund (@app.flow)
  ├── ctx.step("draft_refund", retry=2)  ← calls OpenAI, only reads
  └── ctx.step("issue_credit", retry=2)  ← writes the credit, once per account and order
        INSERT INTO refund_credits ... ON CONFLICT (idempotency_key) DO NOTHING
```

## Why a retry or replay doesn't repeat the credit

1. **Checkpointed steps.** `draft_refund` and `issue_credit` are separate `ctx.step` calls. When `issue_credit` fails and retries (or the flow replays after a crash), `draft_refund` returns its recorded result instead of calling OpenAI again.
2. **A key from the business input.** `issue_credit` builds its key as `sha256("<account>:refund:<order>")`. Every retry attempt and every later flow run for the same order produces the exact same key.
3. **An idempotent write.** `idempotency_key` is the table's primary key and the insert uses `ON CONFLICT (idempotency_key) DO NOTHING`. Only the attempt that wrote the credit inserts a row; the retry inserts nothing and reports `already_issued`.

### When the side effect is an API call

If the credit goes through a payment provider rather than your own database, pass the same key to the provider. Stripe reads it from the `Idempotency-Key` header on `POST` requests:

```python
stripe_client.v1.refunds.create(
    params={"payment_intent": payment_intent_id, "amount": amount_cents},
    options={"idempotency_key": credit_key(account_id, order_id)},
)
```

## Prerequisites

- Python 3.11+
- A local Postgres (for example `brew install postgresql`)
- The [Render CLI](https://render.com/docs/cli) (v2.37.0+ for local durable flows)
- An [OpenAI API key](https://platform.openai.com/api-keys)

## Run locally

```bash
pip install -r requirements.txt
createdb idempotent_side_effects
cp .env.example .env
# Edit .env: set OPENAI_API_KEY and DATABASE_URL. OPENAI_MODEL defaults to gpt-6.2-sol.
```

Start the local dev server. It loads `.env` when it starts:

```bash
render workflows dev -- python main.py
```

In another terminal, verify the flow is registered and run `handle_refund` with `fail_after_credit=true`:

```bash
render workflows flows list --local
render workflows tasks runs start handle_refund --local --input-file refund-fail-once.json
```

The dev server logs show `issue_credit` failing with `Failed on purpose after issuing the credit`, retrying without re-running `draft_refund`, and succeeding with `"status": "already_issued"` and `"credits_for_order": 1`:

```bash
psql idempotent_side_effects -c "SELECT order_id, amount_cents, flow_run_id FROM refund_credits"
```

## Deploy to Render

The [Blueprint](render.yaml) creates the workflow and a Postgres database in the same region, wiring `DATABASE_URL` automatically. Supply `OPENAI_API_KEY` when prompted.

## Trigger from another service

`client.py` starts `handle_refund` for the first ticket twice with the same idempotency key:

```bash
export RENDER_API_KEY=your-render-api-key
export WORKFLOW_SLUG=your-workflow-slug   # defaults to idempotent-side-effects
python client.py
```

The core of it:

```python
from render import Render

render = Render()  # reads RENDER_API_KEY

run = render.workflows.run_flow(
    f"{SLUG}/handle_refund",
    [ticket],
    idempotency_key=f"handle_refund:{ticket['id']}",
)
```

Starting a flow again with the same `idempotency_key` within 24 hours returns the first flow run, while the credit's key in Postgres protects against retries, crash replays, and runs after the 24-hour window.

## Links

- [Render Workflows](https://render.com/docs/workflows)
- [Defining flows](https://render.com/docs/workflows-defining-flows)
- [Workflows SDK for Python](https://render.com/docs/workflows-sdk-python)
- [Render Postgres](https://render.com/docs/postgresql)
- [Stripe idempotent requests](https://docs.stripe.com/api/idempotent_requests)
