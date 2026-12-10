"""
ETL Job Flow Example

This example demonstrates a durable 3-stage ETL (Extract, Transform, Load)
pipeline using Render Workflows Flows and Steps. It showcases:
- Checkpointed inline steps (`ctx.step`) for Extract, Transform, and Load
- Per-step `Retry` policies (retries only the failing stage without re-extracting)
- Catchable `StepError` handling so a load failure preserves earlier stage metrics
- Zero external dependencies with bundled `sample_data.csv`

Use Case: Process customer signup data, validate records, compute statistics
"""

import csv
import logging
from datetime import datetime, timezone
from pathlib import Path

from render import FlowContext, Retry, Workflows
from render.workflows import StepError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

app = Workflows()

# Inline steps default to 0 retries; configure explicit retries for I/O or flaky stages.
STEP_RETRY = Retry(max_retries=2, wait_duration_ms=500, backoff_scaling=2.0)


# ============================================================================
# Plain step functions (run inline in the flow's process via ctx.step)
# ============================================================================


def extract_csv_data(file_path: str) -> list[dict]:
    """Extract raw customer rows from a CSV file (falls back to bundled rows only for sample_data.csv)."""
    logger.info("[EXTRACT] Reading CSV file: %s", file_path)

    path = Path(file_path)
    if not path.exists():
        if file_path != "sample_data.csv":
            raise FileNotFoundError(f"Source CSV file not found: {file_path}")
        logger.warning("[EXTRACT] File %s not found, using built-in sample data", file_path)
        return [
            {"id": "1", "name": "Alice", "email": "alice@example.com", "age": "28", "country": "USA"},
            {"id": "2", "name": "Bob", "email": "bob@example.com", "age": "34", "country": "Canada"},
            {"id": "3", "name": "Charlie", "email": "invalid-email", "age": "invalid", "country": "UK"},
        ]

    with open(path, "r", encoding="utf-8") as csvfile:
        records = list(csv.DictReader(csvfile))

    logger.info("[EXTRACT] Successfully extracted %d records", len(records))
    return records


def validate_record(record: dict) -> dict:
    """Validate and normalize a single customer signup record."""
    errors: list[str] = []
    warnings: list[str] = []

    if not record.get("name"):
        errors.append("Missing name")
    if not record.get("email"):
        errors.append("Missing email")

    email = record.get("email", "")
    if email and "@" not in email:
        errors.append("Invalid email format")

    age: int | None
    try:
        age = int(record.get("age", 0))
        if age < 0 or age > 120:
            errors.append(f"Invalid age: {age}")
            age = None
    except (ValueError, TypeError):
        errors.append(f"Age must be a number: {record.get('age')}")
        age = None

    return {
        "id": record.get("id"),
        "name": record.get("name", "").strip(),
        "email": email.lower().strip() if email else None,
        "age": age,
        "country": record.get("country", "").strip(),
        "is_valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def transform_batch(records: list[dict]) -> dict:
    """Validate and partition a batch of extracted records in-process."""
    logger.info("[TRANSFORM] Validating %d records", len(records))

    valid_records: list[dict] = []
    invalid_records: list[dict] = []

    for record in records:
        validated = validate_record(record)
        if validated["is_valid"]:
            valid_records.append(validated)
        else:
            invalid_records.append(validated)

    result = {
        "valid_records": valid_records,
        "invalid_records": invalid_records,
        "total_processed": len(records),
        "valid_count": len(valid_records),
        "invalid_count": len(invalid_records),
        "success_rate": len(valid_records) / len(records) if records else 0.0,
    }

    logger.info(
        "[TRANSFORM] Complete: %d valid, %d invalid",
        result["valid_count"],
        result["invalid_count"],
    )
    return result


def compute_statistics(
    valid_records: list[dict],
    simulate_load_failure: bool = False,
) -> dict:
    """Aggregate validated records into summary statistics.

    Pass simulate_load_failure=True to observe per-step retries exhausting and
    the flow catching StepError without re-running extract or transform.
    """
    logger.info("[LOAD] Computing statistics for %d records", len(valid_records))

    if simulate_load_failure:
        raise RuntimeError("Simulated destination outage during load_statistics")

    timestamp = datetime.now(timezone.utc).isoformat()
    if not valid_records:
        logger.warning("[LOAD] No valid records to analyze")
        return {
            "total_records": 0,
            "country_distribution": {},
            "age_stats": {},
            "timestamp": timestamp,
        }

    country_counts: dict[str, int] = {}
    for record in valid_records:
        country = record.get("country") or "Unknown"
        country_counts[country] = country_counts.get(country, 0) + 1

    ages = [r["age"] for r in valid_records if r.get("age") is not None]
    age_stats: dict = {}
    if ages:
        age_stats = {
            "min": min(ages),
            "max": max(ages),
            "average": round(sum(ages) / len(ages), 2),
            "count": len(ages),
        }

    statistics = {
        "total_records": len(valid_records),
        "country_distribution": country_counts,
        "age_stats": age_stats,
        "timestamp": timestamp,
    }

    logger.info("[LOAD] Statistics computed: %d records across %d countries", len(valid_records), len(country_counts))
    return statistics


# ============================================================================
# Durable ETL Flow
# ============================================================================


@app.flow
async def run_etl_pipeline(
    ctx: FlowContext,
    source_file: str = "sample_data.csv",
    simulate_load_failure: bool = False,
) -> dict:
    """Durable 3-stage ETL pipeline: extract -> transform -> load.

    Each stage runs inside `ctx.step` so completed stages are checkpointed.
    If `load_statistics` fails and retries (or the worker crashes mid-run),
    `extract_csv` and `transform_records` return their recorded outputs instead
    of running again.
    """
    logger.info("[PIPELINE] Starting ETL flow for %s", source_file)

    # Stage 1: Extract
    raw_records = await ctx.step(
        "extract_csv", extract_csv_data, source_file, retry=STEP_RETRY
    )

    # Stage 2: Transform (validates all records in-process as one checkpointed step)
    transform_result = await ctx.step(
        "transform_records", transform_batch, raw_records, retry=STEP_RETRY
    )

    extract_summary = {
        "records_extracted": len(raw_records),
        "source": source_file,
    }
    transform_summary = {
        "valid_count": transform_result["valid_count"],
        "invalid_count": transform_result["invalid_count"],
        "success_rate": transform_result["success_rate"],
        "invalid_records": transform_result["invalid_records"],
    }

    # Stage 3: Load (with catchable StepError handling if retries exhaust)
    try:
        statistics = await ctx.step(
            "load_statistics",
            compute_statistics,
            transform_result["valid_records"],
            simulate_load_failure,
            retry=STEP_RETRY,
        )
    except StepError as error:
        logger.error("[PIPELINE] load_statistics failed after retries: %s", error)
        return {
            "status": "load_failed",
            "error": str(error),
            "extract": extract_summary,
            "transform": transform_summary,
        }

    return {
        "status": "success",
        "extract": extract_summary,
        "transform": transform_summary,
        "load": {"statistics": statistics},
        "completed_at": statistics["timestamp"],
    }


if __name__ == "__main__":
    app.start()
