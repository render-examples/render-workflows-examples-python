"""
User Onboarding Drip — Durable Multi-Day Sleep Example

Demonstrates durable `ctx.sleep(...)` inside a Render Workflows Flow:
1. Provision a user's workspace (`create_workspace`)
2. Send a welcome email (`send_welcome_email`)
3. Sleep until the first check-in (`FIRST_NUDGE_DELAY`, default "15s" locally / "3d" in prod)
4. Check whether the user has activated (`check_activation`)
5. If not yet activated, send a nudge email, sleep again (`SECOND_NUDGE_DELAY`),
   and notify Customer Success (`notify_cs_team`).

Zero external API keys or databases required. While the flow is sleeping,
Render suspends execution and bills zero compute until the timer fires.
"""

import logging
import os
from datetime import datetime, timezone

from render import FlowContext, Retry, Workflows
from render.workflows import StepError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

app = Workflows()

# Durable sleeps support durations from "5s" up to "30d".
# Use short delays locally ("15s") and multi-day delays in production (e.g. "3d", "4d").
FIRST_NUDGE_DELAY = os.getenv("FIRST_NUDGE_DELAY", "15s")
SECOND_NUDGE_DELAY = os.getenv("SECOND_NUDGE_DELAY", "15s")

SETUP_RETRY = Retry(max_retries=2, wait_duration_ms=500, backoff_scaling=2.0)
EMAIL_RETRY = Retry(max_retries=3, wait_duration_ms=1000, backoff_scaling=2.0)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_workspace(user_id: str, email: str) -> dict:
    """Provision an initial workspace for the new signup (idempotent by user_id)."""
    workspace_id = f"ws_{user_id}"
    idempotency_key = f"workspace:{user_id}"
    logger.info(
        "[SETUP] Provisioned workspace %s for %s (key=%s)",
        workspace_id,
        email,
        idempotency_key,
    )
    return {
        "workspace_id": workspace_id,
        "owner_id": user_id,
        "idempotency_key": idempotency_key,
        "created_at": _now_iso(),
    }


def send_welcome_email(user_id: str, email: str, workspace_id: str) -> dict:
    """Send the day-0 welcome email. Swap this body for Resend/Postmark/SendGrid."""
    idempotency_key = f"welcome-email:{user_id}"
    logger.info(
        "[EMAIL] Sent welcome email to %s for workspace %s (key=%s)",
        email,
        workspace_id,
        idempotency_key,
    )
    return {
        "template": "welcome",
        "to": email,
        "workspace_id": workspace_id,
        "idempotency_key": idempotency_key,
        "sent_at": _now_iso(),
    }


def check_activation(user_id: str, activated_before_nudge: bool) -> dict:
    """Check whether the user completed setup before the nudge timer fired."""
    logger.info(
        "[CHECK] Activation check for %s: activated=%s",
        user_id,
        activated_before_nudge,
    )
    return {
        "user_id": user_id,
        "activated": activated_before_nudge,
        "checked_at": _now_iso(),
    }


def send_nudge_email(user_id: str, email: str, workspace_id: str) -> dict:
    """Send a follow-up activation nudge if the user hasn't finished setup."""
    idempotency_key = f"nudge-email:{user_id}"
    logger.info(
        "[EMAIL] Sent activation nudge to %s for workspace %s (key=%s)",
        email,
        workspace_id,
        idempotency_key,
    )
    return {
        "template": "activation_nudge",
        "to": email,
        "workspace_id": workspace_id,
        "idempotency_key": idempotency_key,
        "sent_at": _now_iso(),
    }


def notify_cs_team(user_id: str, email: str, workspace_id: str) -> dict:
    """Alert Customer Success for high-touch outreach when a signup stays idle."""
    idempotency_key = f"cs-alert:{user_id}"
    logger.info(
        "[CS] Notified Customer Success for idle user %s (%s, %s, key=%s)",
        user_id,
        email,
        workspace_id,
        idempotency_key,
    )
    return {
        "channel": "#customer-success",
        "user_id": user_id,
        "email": email,
        "workspace_id": workspace_id,
        "idempotency_key": idempotency_key,
        "notified_at": _now_iso(),
    }


def resolve_delays(
    first_nudge_delay: str | None,
    second_nudge_delay: str | None,
) -> dict[str, str]:
    """Resolve omitted sleep delays inside a checkpointed step so replays stay deterministic."""
    return {
        "first_nudge": first_nudge_delay or FIRST_NUDGE_DELAY,
        "second_nudge": second_nudge_delay or SECOND_NUDGE_DELAY,
    }


@app.flow
async def onboard_user(
    ctx: FlowContext,
    user_id: str = "usr_1042",
    email: str = "alex@example.com",
    activated_before_nudge: bool = False,
    first_nudge_delay: str | None = None,
    second_nudge_delay: str | None = None,
) -> dict:
    """Durable multi-step onboarding drip using checkpointed steps and ctx.sleep."""
    logger.info("[ONBOARD] Starting onboarding flow for %s (%s)", user_id, email)

    emails_sent: list[dict] = []

    try:
        if first_nudge_delay is None or second_nudge_delay is None:
            resolved = await ctx.step(
                "resolve_delays",
                resolve_delays,
                first_nudge_delay,
                second_nudge_delay,
            )
            first_delay = resolved["first_nudge"]
            second_delay = resolved["second_nudge"]
        else:
            first_delay = first_nudge_delay
            second_delay = second_nudge_delay

        workspace = await ctx.step(
            "create_workspace",
            create_workspace,
            user_id,
            email,
            retry=SETUP_RETRY,
        )

        welcome = await ctx.step(
            "send_welcome_email",
            send_welcome_email,
            user_id,
            email,
            workspace["workspace_id"],
            retry=EMAIL_RETRY,
        )
        emails_sent.append(welcome)

        # Durable timer: execution suspends with zero compute cost until the delay elapses.
        logger.info("[ONBOARD] Sleeping %s before activation check", first_delay)
        await ctx.sleep(first_delay)

        activation = await ctx.step(
            "check_activation",
            check_activation,
            user_id,
            activated_before_nudge,
            retry=SETUP_RETRY,
        )

        if activation["activated"]:
            logger.info("[ONBOARD] %s activated before nudge — ending drip early", user_id)
            return {
                "status": "completed",
                "outcome": "activated_early",
                "flow_run_id": ctx.metadata.flow_run_id,
                "user_id": user_id,
                "workspace": workspace,
                "emails_sent": emails_sent,
                "delays": {"first_nudge": first_delay},
            }

        nudge = await ctx.step(
            "send_nudge_email",
            send_nudge_email,
            user_id,
            email,
            workspace["workspace_id"],
            retry=EMAIL_RETRY,
        )
        emails_sent.append(nudge)

        logger.info("[ONBOARD] Sleeping %s before CS escalation", second_delay)
        await ctx.sleep(second_delay)

        cs_alert = await ctx.step(
            "notify_cs_team",
            notify_cs_team,
            user_id,
            email,
            workspace["workspace_id"],
            retry=EMAIL_RETRY,
        )
    except StepError as error:
        logger.error("[ONBOARD] Onboarding step failed: %s", error)
        return {
            "status": "failed",
            "flow_run_id": ctx.metadata.flow_run_id,
            "user_id": user_id,
            "emails_sent": emails_sent,
            "error": str(error),
        }

    return {
        "status": "completed",
        "outcome": "escalated_to_cs",
        "flow_run_id": ctx.metadata.flow_run_id,
        "user_id": user_id,
        "workspace": workspace,
        "emails_sent": emails_sent,
        "cs_alert": cs_alert,
        "delays": {
            "first_nudge": first_delay,
            "second_nudge": second_delay,
        },
    }


if __name__ == "__main__":
    app.start()
