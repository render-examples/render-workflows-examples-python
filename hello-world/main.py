import random

from render import FlowContext, Retry, TaskContext, Workflows

app = Workflows()


@app.task
def calculate_square(ctx: TaskContext, a: int) -> int:
    return a * a


@app.flow
async def sum_squares(ctx: FlowContext, a: int, b: int) -> int:
    first = await ctx.invoke(calculate_square, a)
    second = await ctx.invoke(calculate_square, b)
    return first + second


@app.task(
    retry=Retry(
        max_retries=3,
        wait_duration_ms=1000,
        backoff_scaling=1.5,
    )
)
def flip_coin(ctx: TaskContext) -> str:
    if random.random() < 0.5:
        raise Exception("Flipped tails! Retrying.")
    return "Flipped heads!"


if __name__ == "__main__":
    app.start()
