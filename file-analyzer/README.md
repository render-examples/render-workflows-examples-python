# File Analyzer — Two-Service Web API + Durable Flow

A two-service example showing how a **FastAPI web service** triggers a **durable Render Workflows Flow** via the Client SDK (`RenderAsync`), complete with a `render.yaml` Blueprint that deploys both services together.

## Architecture

```
User / Frontend
  │  POST /analyze         (sync: run_flow)
  │  POST /analyze/async   (202:  start_flow + idempotency_key)
  │  GET  /runs/{id}       (poll: get_flow_run)
  ▼
API Service (api-service/ — FastAPI + RenderAsync Client SDK)
  │  {WORKFLOW_SERVICE_SLUG}/analyze_file
  ▼
Workflow Service (workflow-service/ — @app.flow)
  └── analyze_file
        ├── ctx.step("parse_csv_data")
        ├── ctx.step("calculate_statistics")
        ├── ctx.step("identify_trends")
        └── ctx.step("generate_insights")
```

## What it shows

- **Durable multi-stage Flow (`workflow-service/main.py`)**: `analyze_file` runs four checkpointed `ctx.step` stages with explicit retries (`STEP_RETRY`) and catchable `StepError` handling.
- **Web API → Flow Client SDK (`api-service/main.py`)**:
  - `POST /analyze` calls `client.workflows.run_flow(...)` (passing an optional `X-Idempotency-Key` header) and returns `flow_run_id` + results.
  - `POST /analyze/async` calls `client.workflows.start_flow(...)` and returns `202 Accepted` with `flow_run_id` and `poll_url`.
  - `GET /runs/{flow_run_id}` calls `client.workflows.get_flow_run(...)` to inspect run status and results.
  - Uploads are capped at **1 MB** (`413 Payload Too Large`) so parsed JSON rows stay under the 4 MB step payload cap; for larger files, upload to object storage and pass a URL or key instead of raw CSV text.
- **Blueprint deployment (`render.yaml`)**: Provisions both the `workflow` service and the `web` service, automatically wiring `WORKFLOW_SERVICE_SLUG` from the workflow service.

Compare with [web-service-api](../web-service-api/) for a minimal two-service API backed by a standalone Task (`start_task`).

## Prerequisites

- Python 3.10+
- The [Render CLI](https://render.com/docs/cli) **2.42.0+** for local development

## Run locally

### 1. Start the Workflow Service

```bash
cd workflow-service
pip install -r requirements.txt
render workflows dev -- python main.py
```

### 2. Start the API Service

In a second terminal:

```bash
cd api-service
pip install -r requirements.txt
RENDER_USE_LOCAL_DEV=true uvicorn main:app --reload --port 8000
```

### 3. Upload a sample CSV

```bash
curl -X POST http://localhost:8000/analyze \
  -F "file=@workflow-service/sample_files/sales_data.csv"
```

Or test the async start + poll flow:

```bash
curl -X POST http://localhost:8000/analyze/async \
  -H "X-Idempotency-Key: sales-q4" \
  -F "file=@workflow-service/sample_files/sales_data.csv"
# Returns {"flow_run_id": "...", "poll_url": "/runs/..."}

curl http://localhost:8000/runs/<flow_run_id>
```

## Deploy to Render with Blueprint

Use `file-analyzer/render.yaml` to deploy both services together:

1. In the Render Dashboard, choose **New → Blueprint** and point to this repository (`file-analyzer/render.yaml`).
2. Supply your `RENDER_API_KEY` when prompted (`WORKFLOW_SERVICE_SLUG` is wired automatically from the workflow service).
3. Test the deployed API:

```bash
curl https://<your-api-service>.onrender.com/health
curl -X POST https://<your-api-service>.onrender.com/analyze \
  -F "file=@workflow-service/sample_files/sales_data.csv"
```
