"""
Zero-key Research Agent on Render Workflows

A flagship starter demonstrating the full Render Workflows Flows + Steps model
with zero external API keys:
1. Checkpointed inline step (ctx.step) with explicit retry policy
2. Bounded durable sleep (ctx.sleep) that suspends and replays on wake
3. Flow-to-task invocation (ctx.invoke) handing off analysis to a registered
   task on isolated compute, with catchable StepError fallback
4. Final checkpointed synthesis step ready to upgrade to OpenAI or Anthropic
"""

import logging
import os

from render import FlowContext, Retry, TaskContext, Workflows
from render.workflows import StepError

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

app = Workflows()

# Inline steps default to 0 retries; configure explicit retries for I/O or API calls.
STEP_RETRY = Retry(max_retries=2, wait_duration_ms=500, backoff_scaling=2.0)

# The invoked analysis task runs on its own container with its own retry policy.
TASK_RETRY = Retry(max_retries=1, wait_duration_ms=500, backoff_scaling=2.0)

# Short enough to run live in a demo while exercising durable sleep (5s minimum, 30d max).
WAIT_DURATION = "10s"


# ============================================================================
# Plain step functions (run inline in the flow's process via ctx.step)
# ============================================================================


def search_docs(topic: str) -> list[dict[str, str]]:
    """Gather deterministic sample sources for the topic (no API keys needed)."""
    logger.info("[search_docs] searching sources for %r", topic)
    return [
        {"source": "docs", "note": f"Core architecture and concepts for {topic}"},
        {"source": "benchmarks", "note": f"Latency and replay profile for {topic}"},
        {"source": "case-studies", "note": f"Production rollout lessons for {topic}"},
    ]


def fallback_analysis(topic: str, docs: list[dict[str, str]]) -> list[str]:
    """Lightweight inline fallback if the isolated analysis task exhausts retries."""
    logger.warning("[fallback_analysis] running fallback for %r", topic)
    sources = ", ".join(d["source"] for d in docs)
    return [f"Fallback summary for {topic} based on {len(docs)} sources ({sources})"]


def synthesize(topic: str, points: list[str], used_fallback: bool) -> dict:
    """Produce a structured research brief.

    Replace the body below with an OpenAI or Anthropic API call once
    OPENAI_API_KEY or ANTHROPIC_API_KEY is configured in your environment.
    """
    has_model_key = bool(
        os.environ.get("OPENAI_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    )
    bullets = "\n".join(f"- {point}" for point in points)
    return {
        "topic": topic,
        "mode": "model-ready" if has_model_key else "zero-key-demo",
        "used_fallback": used_fallback,
        "points": points,
        "summary": f'Research brief for "{topic}":\n{bullets}',
    }


# ============================================================================
# Registered task (runs on its own isolated compute when invoked via ctx.invoke)
# ============================================================================


@app.task(retry=TASK_RETRY)
def analyze_sources(
    ctx: TaskContext,
    topic: str,
    docs: list[dict[str, str]],
    simulate_failure: bool = False,
) -> list[str]:
    """Analyze gathered sources on isolated task compute.

    Pass simulate_failure=True to watch retries exhaust and trigger the flow's
    catchable StepError fallback path.
    """
    logger.info(
        "[analyze_sources] task_run_id=%s analyzing %d sources for %r",
        ctx.metadata.task_run_id,
        len(docs),
        topic,
    )
    if simulate_failure:
        raise RuntimeError(f"Simulated analysis outage for {topic!r}")
    return [f"[{d['source']}] {d['note']} ({topic})" for d in docs]


# ============================================================================
# Durable Flow
# ============================================================================


@app.flow
async def research_agent(
    ctx: FlowContext,
    topic: str = "render workflows",
    simulate_analysis_failure: bool = False,
) -> dict:
    """Durable research flow: step -> durable sleep -> task invoke -> step."""
    # 1. Checkpointed inline step.
    docs = await ctx.step("search_docs", search_docs, topic, retry=STEP_RETRY)

    # 2. Bounded durable sleep (suspends and replays recorded steps on wake).
    await ctx.sleep(WAIT_DURATION)

    # 3. Hand off analysis to a registered task on isolated compute via ctx.invoke.
    #    If the child task exhausts its retries (or OOMs), ctx.invoke raises a
    #    catchable StepError so the flow can fall back cleanly.
    try:
        points = await ctx.invoke(
            analyze_sources, topic, docs, simulate_analysis_failure
        )
        used_fallback = False
    except StepError as error:
        logger.warning("analyze_sources failed (%s); falling back inline", error)
        points = await ctx.step("fallback_analysis", fallback_analysis, topic, docs)
        used_fallback = True

    # 4. Final checkpointed synthesis step.
    return await ctx.step("synthesize", synthesize, topic, points, used_fallback)


if __name__ == "__main__":
    app.start()
