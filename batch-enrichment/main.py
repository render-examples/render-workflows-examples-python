"""
Batch CSV enrichment with the OpenAI Batch API on Render Workflows

Enriches every row of a CSV of companies (industry, size bucket, one-line
summary) through the OpenAI Batch API, which costs half as much as normal API
calls but can take up to 24 hours.

Built as a durable flow with checkpointed steps and durable sleep:
- submit_batch builds the JSONL input, uploads it, and creates (or reuses) a batch.
- A loop checks the batch status in a step and suspends the flow with ctx.sleep
  between checks, releasing compute completely while waiting.
- collect_results downloads, validates, and joins the results back to the rows,
  reporting failed rows without failing the run.
"""

import csv
import hashlib
import io
import json
import logging
import os
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Literal

from openai import APIStatusError, OpenAI
from pydantic import BaseModel, Field, ValidationError
from render import FlowContext, Retry, Workflows

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Read the model from the environment so a retired model is a config change,
# not a code change.
MODEL = os.getenv("OPENAI_MODEL", "gpt-6.2-sol")

# How long the flow durably sleeps between status checks (ctx.sleep accepts
# durations from 5 seconds to 30 days). Small batches often finish in a few
# minutes; large ones can take hours.
POLL_SECONDS = int(os.getenv("BATCH_POLL_SECONDS", "60"))

# Cap poll iterations to stay well below the 10,000-step flow limit
# (2 steps per poll iteration: check_batch_N + sleep). At 60s intervals,
# 2,000 checks covers >33 hours (past OpenAI's 24-hour batch window).
MAX_POLLS = 2_000

# The CSV that ships with this example. Pass a csv_url to enrich your own.
BUNDLED_CSV = pathlib.Path(__file__).parent / "companies.csv"

# Largest CSV load_rows will download. A bigger file is reported as an error
# instead of being read into memory.
MAX_CSV_BYTES = 5 * 1024 * 1024

# OpenAI errors that mean the request itself is wrong: bad key, unknown model,
# invalid input. A retry can't fix them, so steps return them as results.
PERMANENT_ERROR_STATUSES = {400, 401, 403, 404, 422}

# Batch statuses after which nothing changes.
TERMINAL_STATUSES = {"completed", "failed", "expired", "cancelled"}

# Bump this when you change the prompt or schema, so a rerun submits a new
# batch instead of reusing one built with the old prompt.
PROMPT_VERSION = "v1"

INSTRUCTIONS = (
    "You enrich rows of a company list for a sales team. From the company name, "
    "website and description, pick the closest industry, estimate the headcount "
    "bucket, and write a one-sentence summary of what the company does (at most "
    "25 words, no line breaks). Use only the information given."
)

INDUSTRIES = [
    "Software",
    "Fintech",
    "Healthcare",
    "Logistics",
    "Manufacturing",
    "Energy",
    "Agriculture",
    "Education",
    "Media & Entertainment",
    "Professional Services",
    "Other",
]
SIZE_BUCKETS = ["1-10", "11-50", "51-200", "201-1000", "1000+"]

API_RETRY = Retry(max_retries=2, wait_duration_ms=2000, backoff_scaling=2.0)

app = Workflows()


# ============================================================================
# The enrichment schema. The model must answer in this shape (strict JSON
# schema), and collect_results validates every answer against it again.
# ============================================================================


class Enrichment(BaseModel):
    industry: Literal[tuple(INDUSTRIES)]  # type: ignore[valid-type]
    size_bucket: Literal[tuple(SIZE_BUCKETS)]  # type: ignore[valid-type]
    summary: str = Field(min_length=10, max_length=240, pattern=r"^[^\n]+$")


ENRICHMENT_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["industry", "size_bucket", "summary"],
    "properties": {
        "industry": {"type": "string", "enum": INDUSTRIES},
        "size_bucket": {"type": "string", "enum": SIZE_BUCKETS},
        "summary": {"type": "string"},
    },
}


# ============================================================================
# Helpers
# ============================================================================


def check_http_url(url: str) -> None:
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise ValueError(f"only http and https URLs are allowed: {url}")


class HttpOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to http and https URLs."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def load_rows(csv_url: str | None) -> list[dict]:
    """Read the CSV from a URL, or the bundled companies.csv if none is given.

    Steps take the URL rather than the rows, so step arguments stay small no
    matter how big the CSV is (a run's arguments are capped at 4 MB).
    """
    if csv_url:
        # urllib also opens file:// and ftp:// URLs, which would let a caller
        # read files from the worker's machine. Allow only http and https, here
        # and on every redirect.
        check_http_url(csv_url)
        opener = urllib.request.build_opener(HttpOnlyRedirects)
        with opener.open(csv_url, timeout=30) as resp:
            data = resp.read(MAX_CSV_BYTES + 1)
        if len(data) > MAX_CSV_BYTES:
            raise ValueError(f"the CSV is larger than {MAX_CSV_BYTES} bytes")
        text = data.decode("utf-8")
    else:
        text = BUNDLED_CSV.read_text(encoding="utf-8")
    return list(csv.DictReader(io.StringIO(text)))


def split_rows(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Separate rows we can send from rows that fail input checks."""
    valid, invalid, seen = [], [], set()
    for row in rows:
        row_id = (row.get("id") or "").strip()
        if not row_id:
            invalid.append({"id": None, "error": "Row has no id"})
        elif row_id in seen:
            invalid.append({"id": row_id, "error": "Duplicate id"})
        elif not (row.get("company") or "").strip():
            invalid.append({"id": row_id, "error": "Row has no company name"})
        else:
            valid.append(row)
        seen.add(row_id)
    return valid, invalid


def job_key(rows: list[dict]) -> str:
    """A fingerprint of the rows, model and prompt, stored on the batch.

    submit_batch looks for an existing batch with this key before creating
    one, so a retry or a rerun of the same CSV reuses the batch instead of
    paying for a second one.
    """
    payload = json.dumps([MODEL, PROMPT_VERSION, rows], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


def rows_hash(rows: list[dict]) -> str:
    """Hash of the CSV rows only, used to detect source CSV changes between submit and collect."""
    payload = json.dumps(rows, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


def request_line(row: dict) -> str:
    """One line of the batch input file: a Responses API request for one row."""
    return json.dumps(
        {
            "custom_id": row["id"],
            "method": "POST",
            "url": "/v1/responses",
            "body": {
                "model": MODEL,
                "instructions": INSTRUCTIONS,
                "input": json.dumps(
                    {k: row.get(k, "") for k in ("company", "website", "description")}
                ),
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": "company_enrichment",
                        "schema": ENRICHMENT_SCHEMA,
                        "strict": True,
                    }
                },
            },
        }
    )


def output_text(body: dict) -> str | None:
    """The model's text answer from a Responses API body, if there is one."""
    for item in body.get("output", []):
        if item.get("type") == "message":
            for part in item.get("content", []):
                if part.get("type") == "output_text":
                    return part.get("text")
    return None


def openai_client() -> OpenAI | None:
    if not os.getenv("OPENAI_API_KEY"):
        return None
    # Render retries these steps, so turn off the OpenAI client's own retries
    # to keep one retry policy in charge.
    return OpenAI(max_retries=0)


def batch_summary(batch) -> dict:
    counts = batch.request_counts
    return {
        "batch_id": batch.id,
        "status": batch.status,
        "request_counts": counts.model_dump() if counts else None,
        "errors": [e.model_dump() for e in batch.errors.data]
        if batch.errors and batch.errors.data
        else [],
    }


# ============================================================================
# Steps: plain functions that ctx.step runs inline and checkpoints.
# ============================================================================


def submit_batch(csv_url: str | None = None) -> dict:
    """Build the JSONL input from the CSV and submit it as one OpenAI batch."""
    client = openai_client()
    if client is None:
        return {"error": "OPENAI_API_KEY is not set"}

    try:
        rows, invalid = split_rows(load_rows(csv_url))
    except (urllib.error.URLError, ValueError, csv.Error) as e:
        return {"error": f"Could not read the CSV: {e}"}
    if not rows:
        return {"error": "No valid rows to enrich", "invalid": invalid}

    key = job_key(rows)
    try:
        # Reuse a batch for these exact rows if one is running or finished.
        # Batches are listed newest first; only look back two days.
        cutoff = time.time() - 2 * 24 * 3600
        for batch in client.batches.list(limit=100):
            if batch.created_at < cutoff:
                break
            if (batch.metadata or {}).get("job_key") == key and batch.status not in {
                "failed",
                "expired",
                "cancelled",
                "cancelling",
            }:
                logger.info("[SUBMIT] Reusing batch %s (%s)", batch.id, batch.status)
                return {
                    "batch_id": batch.id,
                    "rows": len(rows),
                    "reused": True,
                    "rows_hash": rows_hash(rows),
                }

        jsonl = "\n".join(request_line(row) for row in rows).encode()
        input_file = client.files.create(
            file=("enrichment.jsonl", io.BytesIO(jsonl)), purpose="batch"
        )
        batch = client.batches.create(
            input_file_id=input_file.id,
            endpoint="/v1/responses",
            completion_window="24h",
            metadata={"job_key": key, "source": "render-workflows-batch-enrichment"},
        )
    except APIStatusError as e:
        if e.status_code in PERMANENT_ERROR_STATUSES:
            return {"error": f"OpenAI error {e.status_code}: {e.message}"}
        raise

    logger.info("[SUBMIT] Created batch %s with %d requests", batch.id, len(rows))
    return {
        "batch_id": batch.id,
        "rows": len(rows),
        "reused": False,
        "rows_hash": rows_hash(rows),
    }


def check_batch_status(batch_id: str) -> dict:
    """Fetch the current status of an OpenAI batch once."""
    client = openai_client()
    if client is None:
        return {"batch_id": batch_id, "error": "OPENAI_API_KEY is not set"}

    try:
        batch = client.batches.retrieve(batch_id)
    except APIStatusError as e:
        if e.status_code in PERMANENT_ERROR_STATUSES:
            return {"batch_id": batch_id, "error": f"OpenAI error {e.status_code}: {e.message}"}
        raise

    logger.info("[CHECK] %s: %s %s", batch_id, batch.status, batch.request_counts)
    return batch_summary(batch)


def collect_results(
    batch_id: str,
    csv_url: str | None = None,
    expected_rows_hash: str | None = None,
) -> dict:
    """Download output + error files, validate every answer, and join by row ID."""
    client = openai_client()
    if client is None:
        return {"batch_id": batch_id, "error": "OPENAI_API_KEY is not set"}

    try:
        rows, invalid = split_rows(load_rows(csv_url))
        current_hash = rows_hash(rows)
        if expected_rows_hash and current_hash != expected_rows_hash:
            return {
                "batch_id": batch_id,
                "error": (
                    "Source CSV changed between submit_batch and collect_results "
                    f"(expected rows_hash {expected_rows_hash}, got {current_hash})"
                ),
            }
        batch = client.batches.retrieve(batch_id)
        output = client.files.content(batch.output_file_id).text if batch.output_file_id else ""
        errors = client.files.content(batch.error_file_id).text if batch.error_file_id else ""
    except (urllib.error.URLError, ValueError, csv.Error) as e:
        return {"batch_id": batch_id, "error": f"Could not read the CSV: {e}"}
    except APIStatusError as e:
        if e.status_code in PERMANENT_ERROR_STATUSES:
            return {"batch_id": batch_id, "error": f"OpenAI error {e.status_code}: {e.message}"}
        raise

    # One result line per request, from either file. Expired or cancelled
    # batches still return the requests that finished.
    by_id: dict[str, dict] = {}
    for line in (output + "\n" + errors).splitlines():
        if line.strip():
            result = json.loads(line)
            by_id[result["custom_id"]] = result

    enriched, failed = [], list(invalid)
    for row in rows:
        result = by_id.get(row["id"])
        if result is None:
            failed.append({"id": row["id"], "error": f"No result (batch {batch.status})"})
            continue
        if result.get("error"):
            failed.append(
                {"id": row["id"], "error": result["error"].get("message", str(result["error"]))}
            )
            continue
        response = result.get("response") or {}
        body = response.get("body") or {}
        if response.get("status_code") != 200:
            message = (body.get("error") or {}).get("message", "request failed")
            failed.append({"id": row["id"], "error": f"HTTP {response.get('status_code')}: {message}"})
            continue
        text = output_text(body)
        if text is None:
            failed.append({"id": row["id"], "error": f"No answer (response {body.get('status')})"})
            continue
        try:
            enrichment = Enrichment.model_validate_json(text)
        except ValidationError as e:
            failed.append({"id": row["id"], "error": f"Invalid answer: {e.errors()[0]['msg']}"})
            continue
        enriched.append(
            {
                "id": row["id"],
                "company": row["company"],
                "website": row.get("website", ""),
                **enrichment.model_dump(),
            }
        )

    logger.info("[COLLECT] %s: %d enriched, %d failed", batch_id, len(enriched), len(failed))
    return {
        "batch_id": batch_id,
        "batch_status": batch.status,
        "total": len(rows) + len(invalid),
        "enriched": len(enriched),
        "failed": failed,
        "rows": enriched,
    }


# ============================================================================
# Flow: submit, durably sleep between status checks, then collect results.
# ============================================================================


# Each execution attempt gets 30 minutes. Time suspended in ctx.sleep is excluded,
# and the flow resumes with a fresh timeout for its next attempt.
@app.flow(timeout_seconds=1800)
async def enrich_csv(ctx: FlowContext, csv_url: str | None = None) -> dict:
    """Submit the CSV as a batch, wait with durable ctx.sleep, and return enriched rows."""
    if POLL_SECONDS < 5:
        return {"error": "BATCH_POLL_SECONDS must be at least 5 (ctx.sleep minimum)"}

    submitted = await ctx.step("submit_batch", submit_batch, csv_url, retry=API_RETRY)
    if "error" in submitted:
        return submitted

    batch_id = submitted["batch_id"]
    poll_interval = f"{POLL_SECONDS}s"

    check_num = 0
    while True:
        status_result = await ctx.step(
            f"check_batch_{check_num}",
            check_batch_status,
            batch_id,
            retry=API_RETRY,
        )
        if "error" in status_result:
            return status_result
        if status_result["status"] in TERMINAL_STATUSES:
            break
        check_num += 1
        if check_num >= MAX_POLLS:
            return {
                "batch_id": batch_id,
                "error": f"Batch did not finish after {MAX_POLLS} checks",
                "last_status": status_result["status"],
            }
        # Suspends the flow and releases compute until the next check. On wake,
        # Render replays earlier steps from recorded history without re-running them.
        await ctx.sleep(poll_interval)

    if status_result["status"] == "failed":
        # The input file failed validation, so no request ran.
        return {
            "batch_id": batch_id,
            "error": "Batch failed validation",
            "details": status_result["errors"],
        }

    result = await ctx.step(
        "collect_results",
        collect_results,
        batch_id,
        csv_url,
        submitted.get("rows_hash"),
        retry=API_RETRY,
    )
    return {
        **result,
        "checks": check_num + 1,
        "reused_batch": submitted["reused"],
    }


if __name__ == "__main__":
    app.start()
