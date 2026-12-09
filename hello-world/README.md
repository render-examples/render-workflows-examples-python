# Hello World - Render Workflows (Python)

This hello-world example introduces Render Workflows' core execution model — **durable Flows with checkpointed Steps** as the default for multi-step work, plus **Tasks** for isolated compute and parallel fan-out:

- A durable flow (`hello_flow`) that chains inline checkpointed steps (`ctx.step`), invokes a registered task (`ctx.invoke`), and handles retries + `StepError`
- A minimal registered task (`calculate_square`) invoked both by the flow and directly
- A parallel fan-out task (`sum_squares`) using `ctx.run` and `asyncio.gather`

## What You'll Learn

- How to define a durable flow with `@app.flow` (`async def`) and `FlowContext`
- How to checkpoint inline work with `await ctx.step(name, fn, *args, retry=...)`
- How to configure per-step retries with `Retry` and catch exhausted retries with `StepError`
- How to hand off work from a flow to a registered task with `await ctx.invoke(...)`
- When to use `@app.task` and `ctx.run` + `asyncio.gather` for parallel fan-out

## Example Flow and Tasks

### `hello_flow(ctx, a: int = 3, b: int = 4) -> dict`

The headline durable flow. It runs four checkpointed stages in sequence:

1. `await ctx.step("normalize", normalize, a, b)` — runs a plain function inline and checkpoints its output.
2. `await ctx.invoke(calculate_square, ...)` — hands off squaring each number to the registered `calculate_square` task on its own isolated compute and records the child result.
3. `await ctx.step("flip_coin", flip_coin, retry=STEP_RETRY)` — simulates a flaky call with explicit retries (inline steps default to `0` retries). If all retries fail, it catches `StepError` and continues cleanly.
4. `await ctx.step("compute", compute, ...)` — combines the recorded results into the final summary.

If the instance running `hello_flow` fails mid-run, Render replays `hello_flow` from the top and returns the recorded results of finished steps without re-running them.

### `calculate_square(ctx, a: int) -> int`

The smallest possible task: takes one integer and returns its square. Like every task, it receives a `TaskContext` as its first parameter and runs on its own isolated compute.

### `sum_squares(ctx, a: int, b: int) -> int`

Demonstrates when to reach for a **Task** instead of a Flow: fanning out independent work in parallel across separate compute using `ctx.run(...)` and `asyncio.gather(...)`:

```python
result1, result2 = await asyncio.gather(
    ctx.run(calculate_square, a),
    ctx.run(calculate_square, b),
)
```

## Local Development

### Prerequisites

- Python 3.11+
- The [Render CLI](https://render.com/docs/cli), version 2.42.0 or later (required to run flows with `ctx.invoke` locally)

### Run locally

1. From this template's root, install dependencies and start the local dev server:

    ```bash
    pip install -r requirements.txt
    render workflows dev -- python main.py
    ```

2. In a separate terminal, inspect your registered flows and tasks:

    ```bash
    render workflows flows list --local
    render workflows tasks list --local
    ```

3. Run `hello_flow` locally (the local dev server starts both flows and tasks via `tasks runs start`):

    ```bash
    render workflows tasks runs start hello_flow --local --input='[3, 4]'
    ```

    You can also run the standalone and parallel tasks directly:

    ```bash
    render workflows tasks runs start calculate_square --local --input='[5]'
    render workflows tasks runs start sum_squares --local --input='[3, 4]'
    ```

Expected behavior:

- `hello_flow` with `[3, 4]` returns `{"a_squared": 9, "b_squared": 16, "sum_of_squares": 25, "coin": "Flipped heads!"}` (watching the dev server logs shows `flip_coin` retrying on tails)
- `calculate_square` with `[5]` returns `25`
- `sum_squares` with `[3, 4]` returns `25`

## Deploying to Render

Configure your Workflow service with:

| Option | Value |
| --- | --- |
| Build command | `pip install -r requirements.txt` |
| Start command | `python main.py` |

Once deployed, run `hello_flow` and inspect its recorded steps from the CLI:

```bash
render workflows flows list --workflow <workflow-slug>
render workflows flows runs start <workflow-slug>/hello_flow --input='[3, 4]' -o json
render workflows flows runs show <flow-run-id> -o json
render workflows flows runs steps list <flow-run-id>
```

## Key Concepts

### Flows vs. Tasks

- **Flows (`@app.flow`)** are the default for multi-step orchestration. Flow functions are `async def` and `await` each `ctx.step`, `ctx.sleep`, or `ctx.invoke` call one at a time. Completed steps return their recorded results on replay.
- **Tasks (`@app.task`)** are stateless isolated jobs with their own container, compute plan, and retry policy (up to 3 retries by default). Use tasks for single standalone jobs, heavy/isolated compute, or parallel fan-out via `ctx.run` and `asyncio.gather`.
- **Combine them with `ctx.invoke`:** a flow can delegate isolated or heavy stages to a registered `@app.task` and await its recorded result.

### Step Retries and `StepError`

Unlike tasks, inline steps (`ctx.step`) default to `0` retries. Pass `retry=Retry(...)` for transient failures, and catch `StepError` (from `render.workflows`) when you want fallback behavior after retries are exhausted.

## Troubleshooting

### "Flow not found" or "Task not found"

- Confirm the local dev server is running (`render workflows dev -- python main.py`)
- Run `render workflows flows list --local` (CLI 2.37.0+ separates flows from `tasks list --local`)
- Verify names match: `hello_flow` (flow), `calculate_square` and `sum_squares` (tasks)

### Import or dependency issues

- Confirm dependency install completed from `requirements.txt` (`render==1.14.0`)
- Confirm Python version is 3.11+

## Resources

- [Render Workflows documentation](https://render.com/docs/workflows)
- [Defining flows](https://render.com/docs/workflows-defining-flows)
- [Workflows tutorial](https://render.com/docs/workflows-tutorial)
- [Local development guide](https://render.com/docs/workflows-local-development)
