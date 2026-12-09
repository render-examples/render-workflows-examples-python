"""
Data Pipeline Flow + Task Hybrid Example

Canonical Render Workflows hybrid architecture combining a durable Flow
(`@app.flow`) with parallel Task fan-out (`@app.task` + `ctx.run`) via
`ctx.invoke`:

1. Stage 1 — EXTRACT (parallel via `ctx.invoke`):
   The flow invokes the `extract_all_sources` batch task, which fans out
   `fetch_user_data`, `fetch_transaction_data`, and `fetch_engagement_data`
   concurrently with `asyncio.gather` + `ctx.run`.
2. Stage 2 — TRANSFORM & ENRICH (`ctx.step`):
   Combines the extracted payloads, calculates per-user metrics, and attaches
   geo enrichment in a single checkpointed inline step.
3. Stage 3 — AGGREGATE (`ctx.step`):
   Computes revenue, engagement, segment, and geographic insights in a final
   checkpointed step.
"""

import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone

from render import FlowContext, Retry, TaskContext, Workflows
from render.workflows import StepError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

app = Workflows(
    default_retry=Retry(max_retries=3, wait_duration_ms=2000, backoff_scaling=1.5),
    default_timeout=300,
)

# Inline steps default to 0 retries; configure explicit retries per stage.
STEP_RETRY = Retry(max_retries=2, wait_duration_ms=1000, backoff_scaling=2.0)


def stable_hash(value: str) -> int:
    """Deterministic hash across worker processes (unlike built-in hash())."""
    return int.from_bytes(hashlib.sha256(value.encode()).digest()[:4], "big")


# ============================================================================
# Registered Extraction Tasks (fanned out in parallel via ctx.run)
# ============================================================================


@app.task
async def fetch_user_data(ctx: TaskContext, user_ids: list[str]) -> dict:
    """Fetch user profile data from the user service."""
    logger.info("[SOURCE] Fetching user data for %d users", len(user_ids))

    mock_users = {
        "user_1": {"id": "user_1", "name": "Alice Johnson", "email": "alice@example.com", "plan": "premium"},
        "user_2": {"id": "user_2", "name": "Bob Smith", "email": "bob@example.com", "plan": "basic"},
        "user_3": {"id": "user_3", "name": "Charlie Brown", "email": "charlie@example.com", "plan": "premium"},
        "user_4": {"id": "user_4", "name": "Diana Prince", "email": "diana@example.com", "plan": "basic"},
    }

    users = [
        mock_users.get(uid, {"id": uid, "name": "Unknown", "email": f"{uid}@example.com", "plan": "none"})
        for uid in user_ids
    ]
    return {"success": True, "source": "user_service", "count": len(users), "data": users}


@app.task
async def fetch_transaction_data(ctx: TaskContext, user_ids: list[str], days: int = 30) -> dict:
    """Fetch recent transaction history for users."""
    logger.info("[SOURCE] Fetching transactions for %d users (%d days)", len(user_ids), days)

    now = datetime.now(timezone.utc)
    transactions = []
    for user_id in user_ids:
        num_transactions = stable_hash(user_id) % 10 + 1
        for i in range(num_transactions):
            key = f"{user_id}_{i}"
            h = stable_hash(key)
            transactions.append(
                {
                    "id": f"txn_{key}",
                    "user_id": user_id,
                    "amount": (h % 10000) / 100,
                    "type": ["purchase", "refund", "subscription"][h % 3],
                    "date": (now - timedelta(days=h % days)).isoformat(),
                }
            )

    return {
        "success": True,
        "source": "transaction_service",
        "count": len(transactions),
        "data": transactions,
    }


@app.task
async def fetch_engagement_data(ctx: TaskContext, user_ids: list[str]) -> dict:
    """Fetch user engagement metrics from analytics."""
    logger.info("[SOURCE] Fetching engagement data for %d users", len(user_ids))

    now = datetime.now(timezone.utc)
    engagement = [
        {
            "user_id": user_id,
            "page_views": stable_hash(f"pv_{user_id}") % 1000,
            "sessions": stable_hash(f"sess_{user_id}") % 100,
            "last_active": (now - timedelta(days=stable_hash(user_id) % 30)).isoformat(),
            "feature_usage": {
                "search": stable_hash(f"search_{user_id}") % 50,
                "export": stable_hash(f"export_{user_id}") % 20,
                "share": stable_hash(f"share_{user_id}") % 30,
            },
        }
        for user_id in user_ids
    ]
    return {
        "success": True,
        "source": "analytics_service",
        "count": len(engagement),
        "data": engagement,
    }


@app.task
async def extract_all_sources(ctx: TaskContext, user_ids: list[str]) -> dict:
    """Batch extraction task invoked from the flow via ctx.invoke.

    Fans out all three source tasks concurrently across isolated task compute.
    """
    logger.info("[EXTRACT] Fanning out 3 source tasks for %d users", len(user_ids))
    user_data, transaction_data, engagement_data = await asyncio.gather(
        ctx.run(fetch_user_data, user_ids),
        ctx.run(fetch_transaction_data, user_ids),
        ctx.run(fetch_engagement_data, user_ids),
    )
    return {
        "user_data": user_data,
        "transaction_data": transaction_data,
        "engagement_data": engagement_data,
    }


# ============================================================================
# Plain Inline Step Helpers (run inside the flow via ctx.step)
# ============================================================================


def enrich_with_geo_data(user_email: str) -> dict:
    """Attach deterministic geographic metadata for a user."""
    idx = stable_hash(user_email) % 4
    return {
        "country": ["USA", "Canada", "UK", "Germany"][idx],
        "timezone": ["America/New_York", "America/Toronto", "Europe/London", "Europe/Berlin"][idx],
        "language": ["en-US", "en-CA", "en-GB", "de-DE"][idx],
    }


def calculate_user_metrics(
    user: dict,
    transactions: list[dict],
    engagement: dict,
) -> dict:
    """Compute revenue, engagement score, and segment for one user."""
    user_transactions = [t for t in transactions if t["user_id"] == user["id"]]
    total_spent = sum(t["amount"] for t in user_transactions if t["type"] == "purchase")
    total_refunded = sum(t["amount"] for t in user_transactions if t["type"] == "refund")
    net_revenue = total_spent - total_refunded

    engagement_score = min(
        100,
        (engagement.get("page_views", 0) / 10)
        + (engagement.get("sessions", 0) / 2)
        + sum(engagement.get("feature_usage", {}).values()),
    )

    if user["plan"] == "premium" and net_revenue > 100:
        segment = "high_value"
    elif user["plan"] == "premium":
        segment = "premium"
    elif engagement_score > 50:
        segment = "engaged"
    else:
        segment = "standard"

    return {
        "user_id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "plan": user["plan"],
        "transaction_count": len(user_transactions),
        "total_spent": round(total_spent, 2),
        "total_refunded": round(total_refunded, 2),
        "net_revenue": round(net_revenue, 2),
        "engagement_score": round(engagement_score, 2),
        "segment": segment,
        "page_views": engagement.get("page_views", 0),
        "sessions": engagement.get("sessions", 0),
    }


def transform_and_enrich(
    user_data: dict,
    transaction_data: dict,
    engagement_data: dict,
) -> dict:
    """Combine multi-source records and enrich every user in-process."""
    users = user_data.get("data", [])
    transactions = transaction_data.get("data", [])
    engagement_map = {e["user_id"]: e for e in engagement_data.get("data", [])}

    logger.info("[TRANSFORM] Enriching %d user profiles", len(users))
    enriched_users = []
    for user in users:
        user_engagement = engagement_map.get(user["id"], {})
        metrics = calculate_user_metrics(user, transactions, user_engagement)
        metrics["geo"] = enrich_with_geo_data(user.get("email", f"{user['id']}@example.com"))
        enriched_users.append(metrics)

    return {"success": True, "count": len(enriched_users), "data": enriched_users}


def aggregate_insights(enriched_data: dict) -> dict:
    """Compute segment, revenue, engagement, and geographic insights."""
    users = enriched_data.get("data", [])
    generated_at = datetime.now(timezone.utc).isoformat()
    if not users:
        return {"success": False, "error": "No data to aggregate", "generated_at": generated_at}

    segments: dict[str, int] = {}
    countries: dict[str, int] = {}
    for user in users:
        segments[user["segment"]] = segments.get(user["segment"], 0) + 1
        country = user.get("geo", {}).get("country", "Unknown")
        countries[country] = countries.get(country, 0) + 1

    total_revenue = sum(u["net_revenue"] for u in users)
    avg_revenue = total_revenue / len(users)
    avg_engagement = sum(u["engagement_score"] for u in users) / len(users)
    top_users = sorted(users, key=lambda u: u["net_revenue"], reverse=True)[:5]

    insights = {
        "total_users": len(users),
        "segment_distribution": segments,
        "revenue": {
            "total": round(total_revenue, 2),
            "average_per_user": round(avg_revenue, 2),
            "top_users": [
                {"name": u["name"], "revenue": u["net_revenue"], "segment": u["segment"]}
                for u in top_users
            ],
        },
        "engagement": {
            "average_score": round(avg_engagement, 2),
            "total_page_views": sum(u["page_views"] for u in users),
            "total_sessions": sum(u["sessions"] for u in users),
        },
        "geographic_distribution": countries,
        "generated_at": generated_at,
    }
    logger.info("[AGGREGATE] Insights generated for %d users ($%.2f)", len(users), total_revenue)
    return insights


# ============================================================================
# Durable Flow (orchestrates parallel Task fan-out + checkpointed Steps)
# ============================================================================


@app.flow
async def run_data_pipeline(ctx: FlowContext, user_ids: list[str]) -> dict:
    """Durable data pipeline combining parallel Task extraction with checkpointed Steps."""
    if not user_ids:
        return {"status": "failed", "error": "user_ids must contain at least one user ID"}

    logger.info("[PIPELINE] Starting data pipeline flow for %d users", len(user_ids))

    try:
        # Stage 1: Parallel extraction across isolated task compute via ctx.invoke.
        extracted = await ctx.invoke(extract_all_sources, user_ids)
        user_data = extracted["user_data"]
        transaction_data = extracted["transaction_data"]
        engagement_data = extracted["engagement_data"]

        # Stage 2: Transform & enrich in a checkpointed inline step.
        enriched_data = await ctx.step(
            "transform_and_enrich",
            transform_and_enrich,
            user_data,
            transaction_data,
            engagement_data,
            retry=STEP_RETRY,
        )

        # Stage 3: Aggregate insights in a checkpointed inline step.
        insights = await ctx.step(
            "aggregate_insights",
            aggregate_insights,
            enriched_data,
            retry=STEP_RETRY,
        )
    except StepError as error:
        logger.error("[PIPELINE] Pipeline stage failed: %s", error)
        return {"status": "failed", "error": str(error)}

    if insights.get("success") is False:
        return {
            "status": "failed",
            "error": insights.get("error", "No data to aggregate"),
            "completed_at": insights["generated_at"],
        }

    return {
        "status": "success",
        "user_count": len(user_ids),
        "stages": {
            "extract": {
                "users": user_data["count"],
                "transactions": transaction_data["count"],
                "engagement": engagement_data["count"],
            },
            "transform": {"enriched_users": enriched_data["count"]},
            "aggregate": {"total_users": insights["total_users"]},
        },
        "insights": insights,
        "completed_at": insights["generated_at"],
    }


if __name__ == "__main__":
    app.start()
