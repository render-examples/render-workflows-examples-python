# Data Pipeline — Hybrid Flow + `ctx.invoke` Parallel Fan-Out

A customer analytics pipeline demonstrating Render Workflows' **Flow + Task hybrid pattern**: a durable `@app.flow` orchestrates the pipeline stages with checkpointed `ctx.step` calls while invoking a registered batch `@app.task` via `ctx.invoke` to fan out multi-source extraction in parallel across isolated compute.

## What it shows

- **Durable Flow orchestration (`@app.flow`)**: `run_data_pipeline` checkpoints every stage so failures or replays never repeat completed work
- **Flow → Task parallel fan-out (`ctx.invoke` + `ctx.run`)**: Python flows run one `ctx.*` call at a time, so delegating fan-out to a batch task (`extract_all_sources`) lets `fetch_user_data`, `fetch_transaction_data`, and `fetch_engagement_data` run concurrently via `asyncio.gather` + `ctx.run`
- **Checkpointed transform & aggregation (`ctx.step`)**: `transform_and_enrich` and `aggregate_insights` run inline with explicit per-step retry policies instead of spawning two task containers per user
- **Catchable `StepError` handling**: catches exhausted step or invoked-task errors cleanly without losing observability (note: catching `StepError` returns `status: "failed"` inside a `succeeded` flow run; re-raise if you want failed-run alerting)

## Workflow structure

```
run_data_pipeline (@app.flow)
  ├── ctx.invoke(extract_all_sources)        [Task — parallel fan-out via asyncio.gather + ctx.run]
  │     ├── fetch_user_data
  │     ├── fetch_transaction_data
  │     └── fetch_engagement_data
  ├── ctx.step("transform_and_enrich")       [Inline step — metrics + geo enrichment, retries: 2]
  └── ctx.step("aggregate_insights")         [Inline step — revenue & segment insights, retries: 2]
```

## Run locally

### Prerequisites
- Python 3.11+
- [Render CLI](https://render.com/docs/cli) (v2.42.0+ for local `ctx.invoke`)

### Setup and run

```bash
cd data-pipeline
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
render workflows dev -- python main.py
```

In another terminal, list flows and run `run_data_pipeline`:

```bash
render workflows flows list --local
render workflows tasks runs start run_data_pipeline --local \
  --input='[["user_1", "user_2", "user_3", "user_4"]]'
```

## Deploy to Render

Create a new **Workflow** service in the Render Dashboard (or via a `render.yaml` Blueprint with `type: workflow`):

- **Root Directory:** `data-pipeline`
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `python main.py`

## Trigger via SDK

Once deployed, run the flow via `run_flow` (or `start_flow`):

```python
from render import Render

render = Render()  # reads RENDER_API_KEY

run = render.workflows.run_flow(
    "data-pipeline-workflows/run_data_pipeline",
    [["user_1", "user_2", "user_3", "user_4"]],
)
result = run.results[0]
print(f"Pipeline status: {result['status']}")
print(f"Total revenue: ${result['insights']['revenue']['total']}")
```
