"""
Start a CSV enrichment flow from another service or script, and check on it later.

Requires RENDER_API_KEY. Set WORKFLOW_SLUG to your workflow service's slug
(it defaults to batch-enrichment). Pass a CSV URL as the first argument, or
leave it out to enrich the bundled companies.csv.

A batch can take up to 24 hours, so this starts the flow, prints its ID, and
polls its status. While the flow is waiting between checks via ctx.sleep, its
status is "sleeping" or "suspended".
"""

import json
import os
import sys
import time

from render import Render

# A flow run is finished once it reaches one of these terminal statuses.
# Non-terminal statuses include "pending", "running", "sleeping", "suspended",
# and "paused".
FINISHED = {"succeeded", "failed", "canceled"}

SLUG = os.getenv("WORKFLOW_SLUG", "batch-enrichment")
csv_url = sys.argv[1] if len(sys.argv) > 1 else None

# Render() reads RENDER_API_KEY from the environment.
render = Render()

# Flow input is a list of the flow's arguments. Starting the same CSV twice
# doesn't pay for two batches: submit_batch reuses the batch it already made.
run = render.workflows.start_flow(f"{SLUG}/enrich_csv", [csv_url] if csv_url else [])
print(f"Started flow run {run.id}. Store this ID; you can check it from anywhere.")

# Check every 30 seconds. In a real app, store run.id and check from a cron
# job or a status page instead of looping.
while True:
    details = render.workflows.get_flow_run(run.id)
    status = details.status.value
    if status in FINISHED:
        break
    print(f"  {status}...")
    time.sleep(30)

if status != "succeeded":
    raise SystemExit(f"Flow run {run.id} ended as {status}: {details.error}")

# results is a list holding the flow's return value.
result = details.results[0]
if "error" in result:
    raise SystemExit(f"Enrichment failed: {result}")

print(
    f"\nEnriched {result['enriched']} of {result['total']} rows "
    f"(batch {result['batch_id']}, {result['checks']} status checks)"
)
for row in result["rows"]:
    print(f"  {row['id']}  {row['industry']:<22} {row['size_bucket']:<9} {row['summary']}")
for failure in result["failed"]:
    print(f"  failed: {json.dumps(failure)}")
