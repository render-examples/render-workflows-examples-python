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
        ├── ctx.step("summarize_csv")
        └── ctx.step("build_report")
```

## What it shows

- **Durable multi-stage Flow (`workflow-service/main.py`)**: `analyze_file` runs two steps in sequence. `summarize_csv` parses rows in memory and checkpoints column summaries. `build_report` adds insights and returns the report.
- **Web API → Flow Client SDK (`api-service/main.py`)**:
  - `POST /analyze` calls `client.workflows.run_flow(...)` (passing an optional `X-Idempotency-Key` header) and returns `flow_run_id` + results.
  - `POST /analyze/async` calls `client.workflows.start_flow(...)` and returns `202 Accepted` with `flow_run_id` and `poll_url`.
  - `GET /runs/{flow_run_id}` calls `client.workflows.get_flow_run(...)` to inspect run status and results.
  - Uploads are capped at 1,000,000 bytes (HTTP 413). The synchronous endpoint returns HTTP 422 for a header-only CSV or a report too large to checkpoint.
- **Blueprint deployment (`render.yaml`)**: Provisions both the `workflow` service and the `web` service, automatically wiring `WORKFLOW_SERVICE_SLUG` from the workflow service.

Compare with [web-service-api](../web-service-api/) for a minimal two-service API backed by a standalone Task (`start_task`).

## Prerequisites

- Python 3.10+
- The [Render CLI](https://render.com/docs/cli) **2.37.0+** for local development

## Run locally

### 1. Start the Workflow Service

```bash
cd workflow-service
pip install -r requirements.txt
render workflows dev --port 8212 -- python main.py
```

### 2. Start the API Service

In a second terminal:

```bash
cd api-service
pip install -r requirements.txt
cp .env.example .env
uvicorn main:app --env-file .env --port 8000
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
