"""
Run the research_agent flow locally or against a deployed Render Workflow.

Local dev server (no RENDER_API_KEY needed):
    RENDER_USE_LOCAL_DEV=true python client.py "render workflows"
    RENDER_USE_LOCAL_DEV=true python client.py "render workflows" --simulate-failure

Deployed Render Workflow:
    export RENDER_API_KEY=your-render-api-key
    export WORKFLOW_SLUG=research-agent
    python client.py "render workflows"
"""

import json
import os
import sys

from render import Render
from render.client.errors import FlowRunError, TaskRunError

args = [a for a in sys.argv[1:] if a != "--simulate-failure"]
simulate_failure = "--simulate-failure" in sys.argv[1:]
topic = args[0] if args else "render workflows"
flow_input = [topic, simulate_failure]

render = Render()

if os.environ.get("RENDER_USE_LOCAL_DEV") == "true":
    # The local dev server accepts flow runs through the task-run endpoint.
    try:
        run = render.workflows.run_task("research_agent", flow_input)
    except TaskRunError as error:
        raise SystemExit(f"Local run failed: {error}") from error
    print(json.dumps(run.results[0], indent=2))
else:
    slug = os.environ.get("WORKFLOW_SLUG", "research-agent")
    try:
        run = render.workflows.run_flow(f"{slug}/research_agent", flow_input)
    except FlowRunError as error:
        raise SystemExit(f"Flow run failed: {error}") from error
    print(json.dumps(run.results[0], indent=2))
