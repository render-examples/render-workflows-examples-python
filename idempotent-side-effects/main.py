"""
Idempotent side effects on Render Workflows (Durable Flow)

A refund flow for support tickets. An LLM reads the ticket and drafts a
decision, then the flow issues a refund credit. The LLM step can be retried as
often as needed. The credit must happen once.

Flows checkpoint completed steps, which provides at-least-once execution—NOT
exactly-once external writes. If an attempt fails (or crashes) after the credit
is written to Postgres and before the step completion is recorded, the step
runs again. This example keeps that from double-crediting in two ways:

1. `draft_refund` and `issue_credit` are separate checkpointed `ctx.step` calls
   with independent retry policies. Retrying `issue_credit` never re-runs the
   completed `draft_refund` step.
2. `issue_credit` writes with an idempotency key derived from the business
   input (account and order), using `INSERT ... ON CONFLICT DO NOTHING`. A
   retry or replay finds the credit the first attempt wrote and skips it.

Pass `fail_after_credit=true` to `handle_refund` to fail `issue_credit` once,
right after the credit is written, and watch the step retry skip it.
"""

import hashlib
import json
import logging
import os
import pathlib

import psycopg
from openai import APIStatusError, AsyncOpenAI
from psycopg.rows import dict_row
from pydantic import BaseModel
from render import FlowContext, Retry, Workflows

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Read the model from the environment so a retired model is a config change,
# not a code change.
MODEL = os.getenv("OPENAI_MODEL", "gpt-6.2-sol")

# OpenAI errors that mean the request itself is wrong: unknown model, bad key,
# invalid input. A retry can't fix them, so draft_refund returns them as a
# result instead of raising.
PERMANENT_ERROR_STATUSES = {400, 401, 403, 404, 422}

SCHEMA = (pathlib.Path(__file__).parent / "schema.sql").read_text()

# Inline steps default to 0 retries; configure retries explicitly per step.
LLM_RETRY = Retry(max_retries=2, wait_duration_ms=1000, backoff_scaling=2)
# Safe to retry issue_credit only because the Postgres write is idempotent.
CREDIT_RETRY = Retry(max_retries=2, wait_duration_ms=1000, backoff_scaling=2)

app = Workflows()


# ============================================================================
# Sample orders. In production, read these from your database. The credit
# amount comes from here, not from the model.
# ============================================================================

ORDERS = {
    "ORD-2001": {"status": "delivered", "amount_cents": 4900, "times_charged": 2},
    "ORD-2002": {"status": "processing", "amount_cents": 12000, "times_charged": 1},
    "ORD-2003": {"status": "shipped", "amount_cents": 1550, "times_charged": 1},
}


class RefundDraft(BaseModel):
    """What the model drafts for a ticket."""

    refund: bool
    reason: str
    customer_message: str


# ============================================================================
# Database
# ============================================================================

_schema_applied = False


async def connect() -> psycopg.AsyncConnection:
    """Open a connection and create the table on first use in this process."""
    global _schema_applied
    # autocommit makes each statement durable as soon as it runs, so a credit
    # written before a failure stays written, like a real payment would.
    conn = await psycopg.AsyncConnection.connect(
        os.environ["DATABASE_URL"], autocommit=True, row_factory=dict_row
    )
    if not _schema_applied:
        await conn.execute(SCHEMA)
        _schema_applied = True
    return conn


def credit_key(account_id: str, order_id: str) -> str:
    """The idempotency key for a refund credit.

    Built from the business input, never from the run ID or attempt: every
    attempt and every run for the same account and order gets the same key.
    """
    return hashlib.sha256(f"{account_id}:refund:{order_id}".encode()).hexdigest()


# ============================================================================
# Plain async step functions (run inline via ctx.step)
# ============================================================================


async def draft_refund(ticket: dict, order: dict) -> dict:
    """Ask the model whether the ticket warrants a refund credit, and draft the reply."""
    ticket_id = ticket.get("id", "unknown")
    logger.info("[DRAFT] %s: %s", ticket_id, ticket.get("subject"))

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return {"ticket_id": ticket_id, "error": "OPENAI_API_KEY is not set"}

    # Render retries this step, so turn off the OpenAI client's own retries to
    # keep one retry policy in charge.
    client = AsyncOpenAI(api_key=api_key, max_retries=0)

    try:
        response = await client.responses.parse(
            model=MODEL,
            instructions=(
                "You review support tickets for a refund credit. Approve one only "
                "when the order data shows the customer was charged more than once, "
                "or the order can't be delivered. Write a short customer_message "
                "that tells the customer what happens next. Don't state an amount."
            ),
            input=(
                f"Ticket {ticket_id} from account {ticket.get('account_id')}\n"
                f"Subject: {ticket.get('subject')}\n\n{ticket.get('body', '')}\n\n"
                f"Order {ticket.get('order_id')}: {json.dumps(order)}"
            ),
            text_format=RefundDraft,
        )
    except APIStatusError as e:
        if e.status_code in PERMANENT_ERROR_STATUSES:
            logger.error("[DRAFT] %s: OpenAI error %s, not retrying", ticket_id, e.status_code)
            return {"ticket_id": ticket_id, "error": f"OpenAI error {e.status_code}: {e.message}"}
        raise
    finally:
        await client.close()

    draft = response.output_parsed
    if draft is None:
        raise RuntimeError(f"{ticket_id}: the model returned no draft")

    logger.info("[DRAFT] %s: refund=%s", ticket_id, draft.refund)
    return {"ticket_id": ticket_id, **draft.model_dump()}


async def issue_credit(
    account_id: str,
    order_id: str,
    amount_cents: int,
    customer_message: str,
    flow_run_id: str | None,
    fail_after_credit: bool = False,
) -> dict:
    """Issue a refund credit once per account and order."""
    if not os.getenv("DATABASE_URL"):
        return {"order_id": order_id, "error": "DATABASE_URL is not set"}

    key = credit_key(account_id, order_id)

    async with await connect() as conn:
        row = await (
            await conn.execute(
                """
                INSERT INTO refund_credits
                    (idempotency_key, account_id, order_id, amount_cents, customer_message, flow_run_id)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING idempotency_key
                """,
                (key, account_id, order_id, amount_cents, customer_message, flow_run_id),
            )
        ).fetchone()
        issued = row is not None
        logger.info(
            "[CREDIT] flow %s: %s credit for %s (key %s)",
            flow_run_id,
            "issued" if issued else "already issued, skipped",
            order_id,
            key[:12],
        )

        # The demo switch. Fail right after the credit is written, but only on
        # the attempt that wrote it, so the step retry can succeed.
        if fail_after_credit and issued:
            logger.warning("[CREDIT] flow %s: failing on purpose after the credit", flow_run_id)
            raise RuntimeError("Failed on purpose after issuing the credit (fail_after_credit)")

        # If the credit goes through a payment provider instead, pass the same
        # key to the provider (e.g. Stripe's Idempotency-Key header).

        count = await (
            await conn.execute(
                "SELECT count(*) AS n FROM refund_credits WHERE account_id = %s AND order_id = %s",
                (account_id, order_id),
            )
        ).fetchone()

    return {
        "order_id": order_id,
        "idempotency_key": key,
        "status": "issued" if issued else "already_issued",
        "amount_cents": amount_cents,
        "credits_for_order": count["n"],
    }


# ============================================================================
# Durable Flow
# ============================================================================


@app.flow
async def handle_refund(
    ctx: FlowContext,
    ticket: dict,
    fail_after_credit: bool = False,
) -> dict:
    """Draft a refund decision with the model, then issue the credit if approved."""
    ticket_id = ticket.get("id", "unknown")
    order = ORDERS.get(ticket.get("order_id") or "")
    if order is None:
        return {"ticket_id": ticket_id, "error": f"No known order on ticket {ticket_id}"}

    draft = await ctx.step("draft_refund", draft_refund, ticket, order, retry=LLM_RETRY)
    if "error" in draft:
        return {"ticket_id": ticket_id, "error": draft["error"]}
    if not draft["refund"]:
        return {"ticket_id": ticket_id, "decision": "no_refund", "draft": draft}

    credit = await ctx.step(
        "issue_credit",
        issue_credit,
        ticket["account_id"],
        ticket["order_id"],
        order["amount_cents"],
        draft["customer_message"],
        ctx.metadata.flow_run_id,
        fail_after_credit,
        retry=CREDIT_RETRY,
    )
    if "error" in credit:
        return {"ticket_id": ticket_id, "error": credit["error"]}

    return {"ticket_id": ticket_id, "decision": "refund", "draft": draft, "credit": credit}


if __name__ == "__main__":
    app.start()
