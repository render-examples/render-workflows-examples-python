import asyncio
import random

from render import FlowContext, Retry, TaskContext, Workflows
from render.workflows import StepError

app = Workflows()

# Inline steps default to 0 retries, so give flaky work an explicit Retry policy.
STEP_RETRY = Retry(
    max_retries=5,
    wait_duration_ms=500,
    backoff_scaling=1.5,
)


def normalize(a: int, b: int) -> dict[str, int]:
    return {"a": abs(a), "b": abs(b)}


def flip_coin() -> str:
    if random.random() < 0.5:
        raise RuntimeError("Flipped tails! Retrying.")
    return "Flipped heads!"


def compute(a_squared: int, b_squared: int, coin: str) -> dict:
    return {
        "a_squared": a_squared,
        "b_squared": b_squared,
        "sum_of_squares": a_squared + b_squared,
        "coin": coin,
    }


@app.task
def calculate_square(ctx: TaskContext, a: int) -> int:
    return a * a


@app.flow
async def hello_flow(ctx: FlowContext, a: int = 3, b: int = 4) -> dict:
    # 1. Checkpointed inline step: runs in the flow's process and records its result.
    inputs = await ctx.step("normalize", normalize, a, b)

    # 2. Invoke a registered task on its own isolated compute via ctx.invoke.
    a_squared = await ctx.invoke(calculate_square, inputs["a"])
    b_squared = await ctx.invoke(calculate_square, inputs["b"])

    # 3. Inline step with explicit retries and catchable StepError fallback.
    try:
        coin = await ctx.step("flip_coin", flip_coin, retry=STEP_RETRY)
    except StepError:
        coin = "Flipped tails on every retry"

    # 4. Final checkpointed step combining the recorded results.
    return await ctx.step("compute", compute, a_squared, b_squared, coin)


@app.task
async def sum_squares(ctx: TaskContext, a: int, b: int) -> int:
    # Tasks remain the right primitive for parallel fan-out across separate compute.
    result1, result2 = await asyncio.gather(
        ctx.run(calculate_square, a),
        ctx.run(calculate_square, b),
    )
    return result1 + result2


if __name__ == "__main__":
    app.start()
