"""
Trigger the handle_refund flow from another service or script.

Local dev server (no RENDER_API_KEY needed):
    RENDER_USE_LOCAL_DEV=true python client.py

Deployed Render Workflow (requires RENDER_API_KEY):
    export RENDER_API_KEY=your-render-api-key
    export WORKFLOW_SLUG=idempotent-side-effects
    python client.py
"""

import json
import os
import pathlib

from render import Render
from render.client.errors import FlowRunError, TaskRunError

SLUG = os.getenv("WORKFLOW_SLUG", "idempotent-side-effects")
tickets = json.loads((pathlib.Path(__file__).parent / "tickets.json").read_text())
ticket = tickets[0]

# Render() reads RENDER_API_KEY from the environment when targeting Render.
render = Render()

if os.environ.get("RENDER_USE_LOCAL_DEV") == "true":
    # The local dev server accepts flow runs through the task-run endpoint.
    try:
        run = render.workflows.run_task("handle_refund", [ticket])
    except TaskRunError as error:
        raise SystemExit(f"Local run failed: {error}") from error
    print(f"Local run {run.id} ended as {run.status}")
else:
    # The flow run's idempotency key comes from the ticket, the same way the
    # credit's key comes from the account and order. Repeating the call within
    # 24 hours returns the first flow run instead of starting a second one.
    key = f"handle_refund:{ticket['id']}"
    for call in (1, 2):
        try:
            run = render.workflows.run_flow(
                f"{SLUG}/handle_refund",
                [ticket],
                idempotency_key=key,
            )
        except FlowRunError as error:
            raise SystemExit(f"Flow run failed: {error}") from error
        print(f"Call {call}: flow run {run.id} ended as {run.status}")

result = run.results[0]
print(json.dumps(result, indent=2))
