"""
Start, inspect, and optionally cancel a sleeping `onboard_user` flow run.

Deployed Render Workflow (requires RENDER_API_KEY):
    export RENDER_API_KEY=your-render-api-key
    export WORKFLOW_SLUG=user-onboarding
    python client.py usr_1042 alex@example.com
    python client.py usr_1042 alex@example.com --cancel

Local dev server (runs the flow to completion without RENDER_API_KEY):
    RENDER_USE_LOCAL_DEV=true python client.py usr_1042 alex@example.com
"""

import json
import os
import sys
import time

from render import Render
from render.client.errors import FlowRunError, TaskRunError

SLUG = os.getenv("WORKFLOW_SLUG", "user-onboarding")
FIRST_NUDGE_DELAY = os.getenv("FIRST_NUDGE_DELAY", "15s")
SECOND_NUDGE_DELAY = os.getenv("SECOND_NUDGE_DELAY", "15s")

args = [arg for arg in sys.argv[1:] if arg != "--cancel"]
should_cancel = "--cancel" in sys.argv[1:]
user_id = args[0] if len(args) > 0 else "usr_1042"
email = args[1] if len(args) > 1 else "alex@example.com"
flow_input = [user_id, email, False, FIRST_NUDGE_DELAY, SECOND_NUDGE_DELAY]

render = Render()

if os.environ.get("RENDER_USE_LOCAL_DEV") == "true":
    try:
        run = render.workflows.run_task("onboard_user", flow_input)
    except TaskRunError as error:
        raise SystemExit(f"Local run failed: {error}") from error
    print(f"Local run {run.id} ended as {run.status}")
    print(json.dumps(run.results[0], indent=2))
    raise SystemExit(0)

# Idempotency key guarantees a signup webhook retry won't start a duplicate drip.
idempotency_key = f"onboard-{user_id}"

try:
    first = render.workflows.start_flow(
        f"{SLUG}/onboard_user",
        flow_input,
        idempotency_key=idempotency_key,
    )
    second = render.workflows.start_flow(
        f"{SLUG}/onboard_user",
        flow_input,
        idempotency_key=idempotency_key,
    )
except FlowRunError as error:
    raise SystemExit(f"Failed to start onboarding flow: {error}") from error

print(f"Start #1: flow run {first.id} (status={first.status})")
print(f"Start #2 (same key '{idempotency_key}'): flow run {second.id}")

# Poll briefly so you can observe the flow enter `sleeping` / `suspended`.
for _ in range(10):
    details = render.workflows.get_flow_run(first.id)
    print(f"Status check: {details.status}")
    if details.status in ("sleeping", "suspended"):
        print("Flow is durably sleeping with zero compute cost.")
        break
    if details.status in ("succeeded", "failed", "canceled"):
        print(json.dumps(details.results[0] if details.results else {"error": details.error}, indent=2))
        raise SystemExit(0 if details.status == "succeeded" else 1)
    time.sleep(1)

if should_cancel:
    # Example: user upgraded or unsubscribed while the drip was sleeping.
    render.workflows.cancel_flow_run(first.id)
    after = render.workflows.get_flow_run(first.id)
    print(f"Canceled flow run {first.id}; status is now {after.status}")
else:
    print(f"Leaving flow run {first.id} sleeping. Re-run with --cancel to stop it early.")
