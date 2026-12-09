# Hello World - Render Workflows (Python)

This hello-world example demonstrates three foundational workflow patterns:

- A flow that chains two task runs and combines their results (`sum_squares`)
- A minimal task definition (`calculate_square`)
- A task with custom retry behavior (`flip_coin`)

## What You'll Learn

- How to define flows with `@app.flow` and tasks with `@app.task`
- How to chain task runs from a flow with `ctx.invoke`
- How to customize retry behavior with `Retry`

## Example Flow and Tasks

### `calculate_square(ctx, a: int) -> int`

The smallest possible task: takes one integer and returns its square. Like every
task, it receives a `TaskContext` as its first parameter.

### `sum_squares(ctx, a: int, b: int) -> int`

The flow chains two runs of `calculate_square` in order and sums their results.

```python
first = await ctx.invoke(calculate_square, a)
second = await ctx.invoke(calculate_square, b)
return first + second
```

### `flip_coin(ctx) -> str`

Simulates a coin flip:

- Heads: Returns success
- Tails: Raises an error to trigger retry

Retry policy in this example:

- max retries: `3`
- wait duration: `1000ms`
- backoff scaling: `1.5`

## Local Development

### Prerequisites

- Python 3.11+
- [Render CLI](https://render.com/docs/cli) v2.42.0 or later

### Run locally

1. From this template's root, start the local workflow server:

    ```bash
    pip install -r requirements.txt
    render workflows dev -- python main.py
    ```

2. In a separate terminal, start a flow run:

    ```bash
    render workflows tasks runs start sum_squares --local --input='[3,4]'
    ```

    With `--local`, the `tasks runs` commands work for both flows and tasks.

3. Fetch the result. Replace `trn-abc123` with the run ID from the previous command:

    ```bash
    render workflows tasks runs show trn-abc123 --local
    ```

    The flow returns `25`.

## Deploying to Render

Configure your Workflow service with:

| Option | Value |
| --- | --- |
| Build command | `pip install -r requirements.txt` |
| Start command | `python main.py` |

## Key Concepts

### Registration

Functions decorated with `@app.flow` or `@app.task` are registered when your
service starts via `app.start()`.

### Chaining runs

Inside a flow, `await ctx.invoke(other_task, input)` runs the task on its own
instance and returns its result. The flow can suspend while it waits. Render
supplies the context, so pass only the parameters that follow it in `--input`.

### Retries

Use `@app.task(retry=Retry(...))` when transient failures should be retried automatically.

## Troubleshooting

### "Task not found"

- Confirm the service is running
- Check the definition name. Use `render workflows flows list --local` for
  flows or `render workflows tasks list --local` for tasks.

### Import or dependency issues

- Confirm dependency install completed from `requirements.txt`
- Confirm Python version is 3.11+

## Resources

- [Render Workflows documentation](https://render.com/docs/workflows)
- [Workflows tutorial](https://render.com/docs/workflows-tutorial)
- [Local development guide](https://render.com/docs/workflows-local-development)
