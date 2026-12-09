"""
Send a recorded voice message to the handle_voice_message flow and save the spoken reply.

Local dev server (no RENDER_API_KEY needed):
    RENDER_USE_LOCAL_DEV=true python client.py
    RENDER_USE_LOCAL_DEV=true python client.py my-message.wav

Deployed Render Workflow (requires RENDER_API_KEY):
    export RENDER_API_KEY=your-render-api-key
    export WORKFLOW_SLUG=voice-pipeline
    python client.py
"""

import base64
import os
import pathlib
import sys

from render import Render
from render.client.errors import FlowRunError, TaskRunError

SLUG = os.getenv("WORKFLOW_SLUG", "voice-pipeline")

# Audio travels base64-encoded inside the flow arguments. main.py rejects
# anything bigger than this, so check first.
MAX_AUDIO_BYTES = 2_500_000

here = pathlib.Path(__file__).parent
audio_path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else here / "sample-call.mp3"
audio = audio_path.read_bytes()
if len(audio) > MAX_AUDIO_BYTES:
    raise SystemExit(f"{audio_path} is {len(audio)} bytes; the limit is {MAX_AUDIO_BYTES}")

flow_input = [base64.b64encode(audio).decode(), audio_path.suffix.lstrip(".").lower()]

# Render() reads RENDER_API_KEY from the environment when targeting Render.
render = Render()

if os.environ.get("RENDER_USE_LOCAL_DEV") == "true":
    # The local dev server accepts flow runs through the task-run endpoint.
    try:
        run = render.workflows.run_task("handle_voice_message", flow_input)
    except TaskRunError as error:
        raise SystemExit(f"Local run failed: {error}") from error
else:
    try:
        run = render.workflows.run_flow(f"{SLUG}/handle_voice_message", flow_input)
    except FlowRunError as error:
        raise SystemExit(f"Flow run failed: {error}") from error

result = run.results[0]
if "error" in result:
    raise SystemExit(f"Failed at {result['stage']}: {result['error']}")

print(f"Caller: {result['transcript']}")
print(f"Agent:  {result['reply']}")

out = here / f"reply.{result['audio_format']}"
out.write_bytes(base64.b64decode(result["audio_base64"]))
print(f"Saved the spoken reply to {out}")
