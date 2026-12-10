"""Validate a versioned CSV reference and checkpoint a signup report in three steps."""

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from render import FlowContext, Retry, Workflows
from render.workflows import StepError

app = Workflows()
STEP_RETRY = Retry(max_retries=2, wait_duration_ms=500, backoff_scaling=2.0)
MAX_INVALID_EXAMPLES = 100
MAX_REPORT_BYTES = 3_500_000


def csv_path(source: str) -> Path:
    root = Path.cwd().resolve()
    path = (root / source).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() != ".csv":
        raise ValueError("Choose a CSV in the workflow directory")
    return path


def extract_csv_data(source: str) -> dict:
    digest = hashlib.sha256()
    with csv_path(source).open("rb") as file:
        for chunk in iter(lambda: file.read(65536), b""):
            digest.update(chunk)
    return {"source": source, "sha256": digest.hexdigest()}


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
        "name": (record.get("name") or "").strip(),
        "email": email.lower().strip() if email else None,
        "age": age,
        "country": (record.get("country") or "").strip(),
        "is_valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def transform_batch(reference: dict) -> dict:
    source = csv_path(reference["source"])
    digest = hashlib.sha256()
    valid = invalid = total_age = 0
    min_age = max_age = None
    countries = {}
    rejected = []

    with source.open(encoding="utf-8", newline="") as file:
        # Hash the same bytes the parser consumes, including the original line endings.
        def lines():
            for line in file:
                digest.update(line.encode("utf-8"))
                yield line

        for record in csv.DictReader(lines()):
            row = validate_record(record)
            if not row["is_valid"]:
                invalid += 1
                if len(rejected) < MAX_INVALID_EXAMPLES:
                    rejected.append(row)
                continue
            valid += 1
            country = row["country"] or "Unknown"
            countries[country] = countries.get(country, 0) + 1
            age = row["age"]
            total_age += age
            min_age = age if min_age is None else min(min_age, age)
            max_age = age if max_age is None else max(max_age, age)

    if digest.hexdigest() != reference["sha256"]:
        raise ValueError("Source CSV changed after extraction")

    total = valid + invalid
    report = {
        "transform": {
            "valid_count": valid, "invalid_count": invalid,
            "success_rate": valid / total if total else 0,
            "invalid_records": rejected,
            "invalid_records_truncated": invalid > len(rejected),
        },
        "statistics": {
            "total_records": valid, "country_distribution": countries,
            "age_stats": {"min": min_age, "max": max_age, "average": round(total_age / valid, 2),
                          "count": valid} if valid else {},
        },
    }
    if len(json.dumps(report).encode("utf-8")) > MAX_REPORT_BYTES:
        raise ValueError("Summary too large to checkpoint. Split the source CSV into smaller files.")
    return report


def load_statistics(statistics: dict, simulate_load_failure: bool) -> dict:
    if simulate_load_failure:
        raise RuntimeError("Simulated destination outage during load_statistics")
    return {**statistics, "timestamp": datetime.now(timezone.utc).isoformat()}


@app.flow
async def run_etl_pipeline(
    ctx: FlowContext,
    source_file: str = "sample_data.csv",
    simulate_load_failure: bool = False,
) -> dict:
    reference = await ctx.step("extract_csv", extract_csv_data, source_file, retry=STEP_RETRY)
    report = await ctx.step("transform_records", transform_batch, reference, retry=STEP_RETRY)
    transform = report["transform"]
    extract = {"source": source_file, "records_extracted": transform["valid_count"] + transform["invalid_count"]}

    try:
        statistics = await ctx.step(
            "load_statistics", load_statistics, report["statistics"], simulate_load_failure, retry=STEP_RETRY,
        )
    except StepError as error:
        return {"status": "load_failed", "error": str(error), "extract": extract, "transform": transform}

    return {
        "status": "success", "extract": extract, "transform": transform,
        "load": {"statistics": statistics}, "completed_at": statistics["timestamp"],
    }


if __name__ == "__main__":
    app.start()
