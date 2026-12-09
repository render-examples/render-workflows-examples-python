# User Onboarding Drip (Durable `ctx.sleep`)

A zero-key durable Flow demonstrating multi-day timed waits with `ctx.sleep`:

1. **`create_workspace`** — provisions the user's workspace (checkpointed `ctx.step`)
2. **`send_welcome_email`** — sends the day-0 welcome email (checkpointed `ctx.step`)
3. **`ctx.sleep(FIRST_NUDGE_DELAY)`** — durably sleeps (`"15s"` locally; set `"3d"` in production) with zero compute cost while suspended
4. **`check_activation`** — checks whether the user finished setup; exits early if activated
5. **`send_nudge_email`** → **`ctx.sleep(SECOND_NUDGE_DELAY)`** → **`notify_cs_team`** — follows up and escalates idle signups to Customer Success

## What it shows

- Durable timers via `await ctx.sleep(...)` supporting durations from `"5s"` up to `"30d"`
- Branching on checkpointed state after waking up from a sleep (`activated_before_nudge`)
- Business idempotency keys on both side-effect steps (`welcome-email:<user_id>`) and flow start (`onboard-<user_id>`)
- Client lifecycle control (`client.py`): starting with `start_flow`, deduplicating webhook retries, inspecting `sleeping`/`suspended` status via `get_flow_run`, and canceling a sleeping run with `cancel_flow_run`

## Prerequisites

- Python 3.10+
- The [Render CLI](https://render.com/docs/cli) for local development

## Run locally

```bash
pip install -r requirements.txt
render workflows dev -- python main.py
```

In a second terminal, test both paths:

```bash
# Full drip (sleeps twice, sends nudge + notifies CS)
render workflows runs start onboard_user --input '["usr_1042", "alex@example.com", false]'

# Early activation (wakes after first sleep and exits without nudging)
render workflows runs start onboard_user --input '["usr_1043", "sam@example.com", true]'
```

You can also run the client script against the local dev server:

```bash
RENDER_USE_LOCAL_DEV=true python client.py usr_1042 alex@example.com
```

## Inspect and cancel a sleeping flow on Render

Deploy the workflow service on Render with multi-day delays configured as environment variables:

```bash
FIRST_NUDGE_DELAY=3d
SECOND_NUDGE_DELAY=4d
```

Then start a flow, watch it enter `sleeping` / `suspended`, and optionally cancel it (for example, if the user activates or unsubscribes mid-drip):

```bash
export RENDER_API_KEY=your-render-api-key
export WORKFLOW_SLUG=user-onboarding

# Start with idempotency_key="onboard-usr_1042" and inspect sleeping status
python client.py usr_1042 alex@example.com

# Cancel the sleeping run early
python client.py usr_1042 alex@example.com --cancel
```

## Deploy to Render

1. Create a new **Workflow** service pointing to `user-onboarding/`.
2. **Build command:** `pip install -r requirements.txt`
3. **Start command:** `python main.py`
4. Optional environment variables:
   - `FIRST_NUDGE_DELAY` (e.g. `3d`; default `15s`)
   - `SECOND_NUDGE_DELAY` (e.g. `4d`; default `15s`)
