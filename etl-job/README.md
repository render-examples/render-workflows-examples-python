# ETL Job Flow Example

A durable 3-stage ETL (Extract, Transform, Load) pipeline built with Render Workflows **Flows** and **Steps** (`@app.flow` + `ctx.step`). Zero external dependencies or API keys required.

## What it shows

- **Durable Flow orchestration**: `run_etl_pipeline` chains three checkpointed inline steps (`extract_csv` → `transform_records` → `load_statistics`)
- **Per-step retry policies**: `ctx.step` defaults to 0 retries; explicit `STEP_RETRY` retries only the failing stage without re-running earlier completed stages
- **In-process batch transformation**: validates all CSV records inside a single checkpointed step instead of spawning one task container per row
- **Catchable `StepError` handling**: if `load_statistics` exhausts retries, the flow catches `StepError` and returns a structured partial result preserving the checkpointed extract and transform metrics (note: catching `StepError` marks the flow run itself `succeeded`; re-raise if you want failed-run alerting)
- **Deterministic replay**: timestamps are generated inside `load_statistics` (a step), never directly in the flow body

The extract step returns a filename and SHA-256 digest. The transform step streams the CSV and verifies the digest before saving validation counts, up to 100 rejected rows, and aggregate statistics. Each worker needs the same version of the CSV. This example reads files bundled with the deployment.

## Flow structure

```
run_etl_pipeline (@app.flow)
  ├── ctx.step("extract_csv")        reads sample_data.csv (retries: 2)
  ├── ctx.step("transform_records")  validates & cleans all rows (retries: 2)
  └── ctx.step("load_statistics")    timestamps the aggregate report (retries: 2, catches StepError)
```

## Run locally

### Prerequisites
- Python 3.11+
- [Render CLI](https://render.com/docs/cli) (v2.37.0+ for local durable flows)

### Setup and run

```bash
cd etl-job
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
render workflows dev -- python main.py
```

In another terminal, list registered flows and run `run_etl_pipeline`:

```bash
render workflows flows list --local
render workflows tasks runs start run_etl_pipeline --local --input='["sample_data.csv"]'
```

To watch `load_statistics` retry and trigger the flow's `StepError` handler without re-running `extract_csv` or `transform_records`:

```bash
render workflows tasks runs start run_etl_pipeline --local --input='["sample_data.csv", true]'
```

## Deploy to Render

Create a new **Workflow** service in the Render Dashboard (or via a `render.yaml` Blueprint with `type: workflow`):

- **Root Directory:** `etl-job` (leave empty if this directory is your repo root)
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `python main.py`

## Trigger via SDK

Once deployed, run the flow from another service or script using `run_flow` (or `start_flow`):

```python
from render import Render

# Reads RENDER_API_KEY from the environment.
render = Render()

run = render.workflows.run_flow(
    "etl-job-workflows/run_etl_pipeline",
    ["sample_data.csv"],
)
result = run.results[0]
print(f"Pipeline status: {result['status']}")
print(f"Valid records: {result['transform']['valid_count']}")
```

## Sample data

`sample_data.csv` includes both valid customer signup rows and intentionally invalid rows (missing fields, invalid email formats, out-of-range ages) so you can see valid and invalid records tracked separately.
