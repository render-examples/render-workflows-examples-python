"""
File Analyzer API Service (Web Service + Flow Client SDK)

FastAPI gateway that accepts CSV uploads and invokes the `analyze_file` Flow
on the workflow service via the Render Client SDK (`RenderAsync`):

- POST /analyze            — run the flow and wait for the analysis report (`run_flow`)
- POST /analyze/async      — start the flow and return 202 with `flow_run_id` (`start_flow`)
- GET  /runs/{flow_run_id} — poll status and results (`get_flow_run`)
- GET  /health             — health check and configuration status
"""

import logging
import os
from typing import Any

from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from render import RenderAsync
from render.client.errors import ClientError, FlowRunError, RenderError, TaskRunError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="File Analyzer API",
    description="API service that triggers the durable file analysis Flow",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class AnalysisResponse(BaseModel):
    flow_run_id: str
    status: str
    message: str
    result: Any | None = None


MAX_UPLOAD_BYTES = 1_000_000


class StartedRunResponse(BaseModel):
    flow_run_id: str
    status: str
    idempotency_key: str | None = None
    poll_url: str


class RunStatusResponse(BaseModel):
    flow_run_id: str
    status: str
    result: Any | None = None
    error: str | None = None


class HealthResponse(BaseModel):
    status: str
    render_api_key_configured: bool
    workflow_service_slug_configured: bool
    workflow_service_slug: str | None = None


def is_local_dev() -> bool:
    return os.getenv("RENDER_USE_LOCAL_DEV") == "true"


def get_client() -> RenderAsync:
    if not is_local_dev() and not os.getenv("RENDER_API_KEY"):
        raise HTTPException(
            status_code=500,
            detail="RENDER_API_KEY not configured. Get your API key from Render Dashboard -> Account Settings -> API Keys.",
        )
    return RenderAsync()


def get_flow_identifier(flow_name: str = "analyze_file") -> str:
    if is_local_dev():
        return flow_name
    service_slug = os.getenv("WORKFLOW_SERVICE_SLUG")
    if not service_slug:
        raise HTTPException(
            status_code=500,
            detail="WORKFLOW_SERVICE_SLUG not configured. Set it to your workflow service slug.",
        )
    return f"{service_slug}/{flow_name}"


async def read_csv_upload(file: UploadFile) -> str:
    if not file.filename or not file.filename.endswith(".csv"):
        raise HTTPException(
            status_code=400,
            detail="Only CSV files are supported. Please upload a .csv file.",
        )
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"CSV file exceeds the {MAX_UPLOAD_BYTES:,}-byte upload limit.",
        )
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=400,
            detail="Unable to read file. Please ensure the CSV file is UTF-8 encoded.",
        ) from exc


def normalize_idempotency_key(provided_key: str | None) -> str | None:
    if provided_key and provided_key.strip():
        return provided_key.strip()
    return None


@app.get("/")
async def root():
    return {
        "service": "File Analyzer API",
        "version": "0.2.0",
        "description": "Upload CSV files for durable analysis via Render Workflows Flows",
        "endpoints": {
            "POST /analyze": "Upload a CSV file and wait for the Flow result",
            "POST /analyze/async": "Start the Flow and return 202 with flow_run_id",
            "GET /runs/{flow_run_id}": "Check Flow run status and fetch results",
            "GET /health": "Health check and configuration status",
        },
    }


@app.get("/health", response_model=HealthResponse)
async def health():
    service_slug = os.getenv("WORKFLOW_SERVICE_SLUG")
    return HealthResponse(
        status="healthy",
        render_api_key_configured=bool(os.getenv("RENDER_API_KEY")),
        workflow_service_slug_configured=bool(service_slug),
        workflow_service_slug=service_slug,
    )


@app.post("/analyze", response_model=AnalysisResponse)
async def analyze_file(
    file: UploadFile = File(...),
    x_idempotency_key: str | None = Header(default=None),
):
    """Upload a CSV file, run the durable `analyze_file` Flow, and return the report."""
    file_content = await read_csv_upload(file)
    client = get_client()
    flow_identifier = get_flow_identifier("analyze_file")
    idempotency_key = normalize_idempotency_key(x_idempotency_key)

    logger.info("Running flow %s for %s (key=%s)", flow_identifier, file.filename, idempotency_key)

    try:
        if is_local_dev():
            run = await client.workflows.run_task(flow_identifier, [file_content])
        else:
            run = await client.workflows.run_flow(
                flow_identifier,
                [file_content],
                idempotency_key=idempotency_key,
            )

        status = run.status.value if hasattr(run.status, "value") else str(run.status)
        result = run.results[0] if run.results else None
        if not isinstance(result, dict) or "success" not in result:
            raise HTTPException(status_code=502, detail="Workflow returned no analysis report")
        if not result["success"]:
            raise HTTPException(status_code=422, detail=result["error"])
        return AnalysisResponse(
            flow_run_id=run.id,
            status=status,
            message=f"File '{file.filename}' analyzed successfully",
            result=result,
        )
    except (FlowRunError, TaskRunError) as exc:
        logger.error("Flow run failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"Workflow flow failed: {exc}") from exc
    except RenderError as exc:
        logger.error("Render API error: %s", exc)
        raise HTTPException(status_code=502, detail=f"Render API error: {exc}") from exc


@app.post("/analyze/async", status_code=202, response_model=StartedRunResponse)
async def analyze_file_async(
    file: UploadFile = File(...),
    x_idempotency_key: str | None = Header(default=None),
):
    """Start the durable `analyze_file` Flow asynchronously and return 202 with `flow_run_id`."""
    file_content = await read_csv_upload(file)
    client = get_client()
    flow_identifier = get_flow_identifier("analyze_file")
    idempotency_key = normalize_idempotency_key(x_idempotency_key)

    logger.info("Starting flow %s for %s (key=%s)", flow_identifier, file.filename, idempotency_key)

    try:
        if is_local_dev():
            run = await client.workflows.start_task(flow_identifier, [file_content])
            run_id = run.id
            status = "pending"
        else:
            run = await client.workflows.start_flow(
                flow_identifier,
                [file_content],
                idempotency_key=idempotency_key,
            )
            run_id = run.id
            status = run.status.value if hasattr(run.status, "value") else str(run.status)

        return StartedRunResponse(
            flow_run_id=run_id,
            status=status,
            idempotency_key=idempotency_key,
            poll_url=f"/runs/{run_id}",
        )
    except RenderError as exc:
        logger.error("Render API error: %s", exc)
        raise HTTPException(status_code=502, detail=f"Render API error: {exc}") from exc


@app.get("/runs/{flow_run_id}", response_model=RunStatusResponse)
async def get_run_status(flow_run_id: str):
    """Fetch the current status and result of a Flow run by `flow_run_id`."""
    client = get_client()

    try:
        if is_local_dev():
            run = await client.workflows.get_task_run(flow_run_id)
        else:
            run = await client.workflows.get_flow_run(flow_run_id)

        status = run.status.value if hasattr(run.status, "value") else str(run.status)
        return RunStatusResponse(
            flow_run_id=run.id,
            status=status,
            result=run.results[0] if run.results else None,
            error=run.error if isinstance(run.error, str) else None,
        )
    except ClientError as exc:
        if exc.status_code == 404:
            raise HTTPException(status_code=404, detail=f"Flow run {flow_run_id} not found") from exc
        raise HTTPException(status_code=exc.status_code or 400, detail=str(exc)) from exc
    except RenderError as exc:
        logger.error("Render API error: %s", exc)
        raise HTTPException(status_code=502, detail=f"Render API error: {exc}") from exc


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
