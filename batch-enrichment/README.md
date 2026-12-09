# Batch CSV enrichment with the OpenAI Batch API

Enrich every row of a CSV (industry, size bucket, one-line summary) through the [OpenAI Batch API](https://platform.openai.com/docs/guides/batch) at half the price of normal API calls, using a Render Workflows **durable flow** with `ctx.sleep` to wait for the batch with zero idle compute.

## What it shows

- A durable [flow](https://render.com/docs/workflows-defining-flows) (`@app.flow`) with checkpointed inline steps (`ctx.step`) and durable sleep (`ctx.sleep`)
- Zero idle compute while waiting on a multi-hour external job: `await ctx.sleep(...)` suspends the flow and releases its container between status checks
- Per-step retry policies for OpenAI API calls without repeating earlier steps on replay
- An idempotent submit: a retry or rerun reuses the batch it already created, so it never pays twice
- Passing a CSV URL instead of raw rows to stay under the 4 MB step argument limit
- Validating every model answer with Pydantic, joining results back to rows by ID, and returning failed rows instead of failing the run
- Starting a long flow run from another service (`start_flow`) and polling `get_flow_run` across `sleeping` / `suspended` states

## Flow

```
enrich_csv (flow: suspends during ctx.sleep, replays finished steps from history)
  ├── step "submit_batch"      builds JSONL, uploads it, creates or reuses the batch (retries 2×)
  ├── loop until terminal:
  │     ├── step "check_batch_N"  checks batch status once (retries 2×)
  │     └── ctx.sleep("60s")      suspends flow & releases compute until next check
  └── step "collect_results"   downloads output + error files, validates, joins by row ID (retries 2×)
```

## How durable sleep replaces polling containers

An OpenAI batch can take anywhere from a few minutes to 24 hours. Without durable sleep, waiting on an external batch job meant holding an idle container open in a `sleep` loop (paying for idle memory and hitting a 24-hour single-attempt timeout ceiling) or abusing task retries as a polling timer (which pollutes retry history and burns retry budget on normal waits).

With a durable flow and `await ctx.sleep(poll_interval)`:

- **Zero idle compute during waits.** Between status checks, the flow suspends and releases its compute container completely. You only pay for the brief moments each `check_batch_N` step runs.
- **No 24-hour single-attempt ceiling.** Each awake attempt gets a fresh timeout (`timeout_seconds=1800` here), while individual `ctx.sleep` calls support durations from **5 seconds up to 30 days**.
- **Clean replay and step history.** When the timer fires, Render replays `enrich_csv` from the top, returning recorded results for `submit_batch` and earlier `check_batch_N` steps without re-calling OpenAI. Every check and sleep appears cleanly in the flow run's step history, and `API_RETRY` is reserved strictly for real transient OpenAI errors.

## Prerequisites

- Python 3.11+
- The [Render CLI](https://render.com/docs/cli), version 2.42.0 or later (required to run flows with `ctx.sleep` locally)
- An [OpenAI API key](https://platform.openai.com/api-keys) with Batch API access

## Run locally

```bash
pip install -r requirements.txt
cp .env.example .env
# Edit .env and set OPENAI_API_KEY. OPENAI_MODEL defaults to gpt-6.2-sol.
```

Start the local dev server. It loads `.env` when it starts:

```bash
render workflows dev -- python main.py
```

In another terminal, confirm `enrich_csv` is registered as a flow and run it on the bundled `companies.csv` (12 rows). Input is a JSON array of the flow's arguments, and `enrich_csv` takes an optional CSV URL:

```bash
render workflows flows list --local
render workflows tasks runs start enrich_csv --local --input='[]'
```

Small batches often finish within a few minutes, though OpenAI's SLA is up to 24 hours. The run returns the enriched rows plus a `failed` list. Row `C-011` has no company name, so it's reported as failed without being sent.

For a one-request test, use [sample.csv](./sample.csv). It contains Bluefin Payroll and the row with the missing company name. Pass its raw HTTPS URL as the flow argument.

To enrich your own CSV, host it at an `http` or `https` URL the workflow can reach. It needs `id` and `company` columns; `website` and `description` are optional. Other URL schemes, such as `file://`, and files over 5 MB are rejected (`MAX_CSV_BYTES` in `main.py`):

```bash
render workflows tasks runs start enrich_csv --local --input='["https://example.com/leads.csv"]'
```

## Deploy to Render

1. Push this folder to a Git repository Render can access.
2. In the Render Dashboard, click **New > Workflow** and connect the repository.
3. Set these fields:

   | Field | Value |
   |---|---|
   | Language | Python |
   | Root Directory | `batch-enrichment` (the folder that holds `main.py`). Leave it empty if this folder is the repository root. |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `python main.py` |
   | Region | Any |
   | Environment variables | `OPENAI_API_KEY`, and optionally `OPENAI_MODEL` and `BATCH_POLL_SECONDS` (default `60`, minimum `5`) |

4. Create the workflow. Once the first version is ready, run `enrich_csv` from the Dashboard with the input `[]`, or trigger and inspect it with the CLI:

   ```bash
   render workflows flows runs start <workflow-slug>/enrich_csv --input='[]' -o json
   render workflows flows runs show <flow-run-id> -o json
   render workflows flows runs steps list <flow-run-id>
   ```

## Trigger from another service

`client.py` starts `enrich_csv`, prints the flow run ID, and checks the run every 30 seconds until it finishes:

```bash
export RENDER_API_KEY=your-render-api-key
export WORKFLOW_SLUG=your-workflow-slug   # defaults to batch-enrichment
python client.py                          # or: python client.py https://example.com/leads.csv
```

The core of it:

```python
from render import Render

render = Render()  # reads RENDER_API_KEY

run = render.workflows.start_flow(f"{SLUG}/enrich_csv", [])
# ...later, from anywhere that has the flow run ID:
details = render.workflows.get_flow_run(run.id)
if details.status.value == "succeeded":
    result = details.results[0]  # results is a list holding the flow's return value
    print(result["enriched"], result["failed"])
```

While the flow is waiting inside `ctx.sleep`, `details.status.value` is `"sleeping"` or `"suspended"`. A batch can take hours, so store the flow run ID and check it later (from a cron job or status page) instead of holding a request open with `run_flow`.

## Limits and gotchas

- **`ctx.sleep` duration bounds and step count.** Each `ctx.sleep` duration must be between **5 seconds and 30 days** (`BATCH_POLL_SECONDS` must be at least `5`). A flow run can record up to 10,000 steps; each poll iteration uses 2 steps (`check_batch_N` + `sleep`), so at 60-second intervals a full 24-hour wait uses ~2,880 steps. Raise `BATCH_POLL_SECONDS` (e.g. `300`) for even fewer steps. See [limits](https://render.com/docs/workflows-limits).
- **Flow determinism.** Code in the flow body outside `ctx.step` must make the same `ctx` calls in the same order on every replay. Keep `BATCH_POLL_SECONDS` fixed for active runs, and keep all I/O and clock reads inside steps.
- **At-least-once step execution.** `submit_batch` is safe to retry or rerun because it checks for an existing batch with the same `job_key` (a hash of the rows, model, and `PROMPT_VERSION`) before creating one. Bump `PROMPT_VERSION` when you change the prompt or schema so a rerun submits a fresh batch.
- **Arguments are capped at 4 MB.** Steps pass the CSV URL and `batch_id`, never raw rows. `enrich_csv` returns the enriched rows inline, which is fine for a few thousand rows; for very large files, write the results to Postgres or object storage inside `collect_results` and return a summary count.
- **Batch API limits.** Up to 50,000 requests and 200 MB per batch, and output order doesn't match input order (results are joined by `custom_id`). See [OpenAI's batch guide](https://platform.openai.com/docs/guides/batch).
- **Errors a retry can't fix are returned, not raised.** A missing `OPENAI_API_KEY`, an unreadable CSV, an OpenAI 400/401/403/404/422, or a batch that fails validation comes back as `{"error": ...}`.
- **Run results are kept for 30 days.** Save enriched rows to your own storage if you need them longer. OpenAI keeps batch output files for 30 days by default.

## Links

- [Render Workflows](https://render.com/docs/workflows)
- [Defining flows](https://render.com/docs/workflows-defining-flows)
- [Limits and pricing](https://render.com/docs/workflows-limits)
- [Triggering runs](https://render.com/docs/workflows-running)
- [Workflows SDK for Python](https://render.com/docs/workflows-sdk-python)
- [OpenAI Batch API](https://platform.openai.com/docs/guides/batch)
