"""
File Analyzer Workflow Service (Durable Flow)

Defines the `analyze_file` Flow for analyzing uploaded CSV files:
1. `parse_csv_data`        — parse CSV text into structured rows and columns
2. `calculate_statistics`  — compute min/max/avg/sum for numeric columns
3. `identify_trends`       — compute frequency distributions for categorical columns
4. `generate_insights`     — combine statistics and trends into a summary report

Each stage runs as a checkpointed `ctx.step` with explicit retries so a failure
or worker restart resumes from the last completed stage instead of reparsing.
"""

import csv
import io
import json
import logging
from datetime import datetime, timezone

from render import FlowContext, Retry, Workflows
from render.workflows import StepError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

app = Workflows(default_timeout=300)

STEP_RETRY = Retry(max_retries=2, wait_duration_ms=1000, backoff_scaling=1.5)
MAX_PARSED_BYTES = 3_500_000  # Keep checkpointed JSON well under Render's 4 MB step cap


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_csv_data(file_content: str) -> dict:
    """Parse raw CSV text into structured rows and column metadata."""
    logger.info("[PARSE] Starting CSV parsing")

    try:
        rows = list(csv.DictReader(io.StringIO(file_content)))
        if not rows:
            logger.warning("[PARSE] No data rows found in CSV")
            return {
                "success": False,
                "error": "No data rows found",
                "rows": [],
                "columns": [],
                "row_count": 0,
            }

        columns = list(rows[0].keys())
        result = {
            "success": True,
            "rows": rows,
            "columns": columns,
            "row_count": len(rows),
            "parsed_at": _now_iso(),
        }
        serialized_bytes = len(json.dumps(result).encode("utf-8"))
        if serialized_bytes > MAX_PARSED_BYTES:
            logger.warning(
                "[PARSE] Parsed JSON payload (%d bytes) exceeds %d-byte limit",
                serialized_bytes,
                MAX_PARSED_BYTES,
            )
            return {
                "success": False,
                "error": (
                    f"Parsed CSV payload ({serialized_bytes:,} bytes) exceeds the "
                    f"{MAX_PARSED_BYTES:,}-byte step limit. Upload larger files to object "
                    "storage and pass a reference or summarize columns instead of rows."
                ),
                "rows": [],
                "columns": columns,
                "row_count": len(rows),
            }
        logger.info("[PARSE] Successfully parsed %d rows with %d columns", len(rows), len(columns))
        return result
    except Exception as exc:
        logger.error("[PARSE] Error parsing CSV: %s", exc)
        return {
            "success": False,
            "error": str(exc),
            "rows": [],
            "columns": [],
            "row_count": 0,
        }


def calculate_statistics(data: dict) -> dict:
    """Calculate numeric column statistics from parsed CSV rows."""
    logger.info("[STATS] Calculating statistics")

    if not data["success"] or not data["rows"]:
        return {"success": False, "error": "No data available for statistics"}

    rows = data["rows"]
    columns = data["columns"]

    numeric_columns: list[str] = []
    numeric_data: dict[str, list[float]] = {}

    for col in columns:
        try:
            values = [float(row[col]) for row in rows if row.get(col) and row[col].strip()]
            if values:
                numeric_columns.append(col)
                numeric_data[col] = values
        except (ValueError, TypeError):
            pass

    statistics = {}
    for col in numeric_columns:
        values = numeric_data[col]
        statistics[col] = {
            "min": min(values),
            "max": max(values),
            "avg": sum(values) / len(values),
            "sum": sum(values),
            "count": len(values),
        }

    logger.info("[STATS] Calculated statistics for %d numeric columns", len(numeric_columns))
    return {
        "success": True,
        "numeric_columns": numeric_columns,
        "statistics": statistics,
        "total_rows": len(rows),
        "calculated_at": _now_iso(),
    }


def identify_trends(data: dict) -> dict:
    """Identify categorical distributions and top values from parsed CSV rows."""
    logger.info("[TRENDS] Identifying trends")

    if not data["success"] or not data["rows"]:
        return {"success": False, "error": "No data available for trend analysis"}

    rows = data["rows"]
    columns = data["columns"]

    categorical_analysis = {}
    for col in columns:
        values = [row.get(col, "") for row in rows if row.get(col)]
        unique_values = set(values)

        if len(unique_values) < len(rows) / 2:
            value_counts: dict[str, int] = {}
            for val in values:
                value_counts[val] = value_counts.get(val, 0) + 1

            sorted_counts = sorted(value_counts.items(), key=lambda x: x[1], reverse=True)
            categorical_analysis[col] = {
                "unique_count": len(unique_values),
                "total_count": len(values),
                "top_5": sorted_counts[:5],
                "distribution": dict(sorted_counts),
            }

    logger.info("[TRENDS] Analyzed %d categorical columns", len(categorical_analysis))
    return {
        "success": True,
        "categorical_columns": list(categorical_analysis.keys()),
        "categorical_analysis": categorical_analysis,
        "analyzed_at": _now_iso(),
    }


def generate_insights(stats: dict, trends: dict, metadata: dict) -> dict:
    """Combine statistics and trends into a human-readable insights report."""
    logger.info("[INSIGHTS] Generating insights report")

    key_findings = []
    if stats.get("success") and stats.get("statistics"):
        for col, stat in stats["statistics"].items():
            key_findings.append(
                {
                    "type": "numeric",
                    "column": col,
                    "finding": (
                        f"{col}: avg={stat['avg']:.2f}, min={stat['min']:.2f}, "
                        f"max={stat['max']:.2f}, sum={stat['sum']:.2f}"
                    ),
                }
            )

    if trends.get("success") and trends.get("categorical_analysis"):
        for col, analysis in trends["categorical_analysis"].items():
            top_value = analysis["top_5"][0] if analysis["top_5"] else None
            if top_value:
                key_findings.append(
                    {
                        "type": "categorical",
                        "column": col,
                        "finding": (
                            f"{col}: Most common value is '{top_value[0]}' "
                            f"({top_value[1]} occurrences, {len(analysis['distribution'])} unique values)"
                        ),
                    }
                )

    logger.info("[INSIGHTS] Generated %d key findings", len(key_findings))
    return {
        "success": True,
        "summary": {
            "total_rows": metadata.get("row_count", 0),
            "total_columns": len(metadata.get("columns", [])),
            "numeric_columns_count": len(stats.get("numeric_columns", [])),
            "categorical_columns_count": len(trends.get("categorical_columns", [])),
        },
        "key_findings": key_findings,
        "generated_at": _now_iso(),
    }


@app.flow
async def analyze_file(ctx: FlowContext, file_content: str) -> dict:
    """Durable 4-stage CSV analysis flow with checkpointed steps."""
    logger.info("[ANALYZE_FILE] Starting durable file analysis flow")

    try:
        parsed_data = await ctx.step("parse_csv_data", parse_csv_data, file_content, retry=STEP_RETRY)
        if not parsed_data["success"]:
            logger.error("[ANALYZE_FILE] Failed to parse CSV data")
            return {
                "success": False,
                "error": "Failed to parse CSV data",
                "details": parsed_data.get("error"),
            }

        stats = await ctx.step("calculate_statistics", calculate_statistics, parsed_data, retry=STEP_RETRY)
        trends = await ctx.step("identify_trends", identify_trends, parsed_data, retry=STEP_RETRY)
        insights = await ctx.step(
            "generate_insights",
            generate_insights,
            stats,
            trends,
            parsed_data,
            retry=STEP_RETRY,
        )
    except StepError as error:
        logger.error("[ANALYZE_FILE] Analysis stage failed: %s", error)
        return {"success": False, "error": str(error)}

    logger.info("[ANALYZE_FILE] Analysis flow completed successfully")
    return {
        "success": True,
        "flow_run_id": ctx.metadata.flow_run_id,
        "file_metadata": {
            "row_count": parsed_data["row_count"],
            "columns": parsed_data["columns"],
        },
        "statistics": stats,
        "trends": trends,
        "insights": insights,
        "completed_at": insights["generated_at"],
    }


if __name__ == "__main__":
    app.start()
