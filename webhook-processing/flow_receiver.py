import json
import logging
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from render import RenderAsync

from signature import signature_ok

app = FastAPI()
secret = os.environ["GITHUB_WEBHOOK_SECRET"].encode()
slug = os.environ["WORKFLOW_SLUG"]
if not secret or not slug:
    raise RuntimeError("Set GITHUB_WEBHOOK_SECRET and WORKFLOW_SLUG")
render = RenderAsync()


@app.post("/webhooks/github")
async def github_webhook(request: Request):
    body = await request.body()
    if not signature_ok(secret, body, request.headers.get("X-Hub-Signature-256")):
        return JSONResponse({"detail": "Bad signature"}, status_code=401)
    delivery_id = request.headers.get("X-GitHub-Delivery")
    event = request.headers.get("X-GitHub-Event")
    if not delivery_id or not event:
        return JSONResponse({"detail": "Missing GitHub headers"}, status_code=400)
    if event != "issues":
        return {"ignored": event}

    try:
        payload = json.loads(body)
        repo = payload["repository"]["full_name"]
        issue = payload["issue"]["number"]
        action = payload["action"]
        if not isinstance(repo, str) or not repo or type(issue) is not int or issue < 1:
            raise ValueError("Invalid repository or issue number")
        if not isinstance(action, str) or not action:
            raise ValueError("Missing action")
    except (ValueError, KeyError, TypeError):
        return JSONResponse({"detail": "Invalid issue payload"}, status_code=400)

    try:
        run = await render.workflows.start_flow(
            f"{slug}/summarize_issue", [repo, issue, action], idempotency_key=delivery_id
        )
    except Exception:
        logging.exception("Could not start summarize_issue")
        return JSONResponse({"detail": "Could not start the flow"}, status_code=503)
    return JSONResponse({"delivery_id": delivery_id, "run_id": run.id}, status_code=202)
