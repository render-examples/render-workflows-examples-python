# AI Chat Turns on Render Workflows

A chat app where each turn of a conversation runs as a Render Workflows task: a FastAPI service stores messages in Postgres, a workflow task writes each reply, and the API tells the client when the reply is ready.

## What it shows

- Starting a task from a web service and returning `202 Accepted` right away
- One turn at a time per conversation, enforced with a claim in Postgres
- Idempotency keys at both levels: on the task run (from the message ID) and on a tool's write (from the conversation and order)
- Learning when a run ends from the task-run events stream, with polling as a fallback
- Finishing interrupted turns after the API restarts, for example during a deploy
- Returning errors a retry can't fix as results instead of raising

> **Why a Task (not a Flow)?** Each user message dispatches a single self-contained agent turn (`run_turn`) backed by Postgres conversation state, so a standalone Task gives minimal latency and straightforward 202 dispatch. For multi-step or multi-turn orchestration inside one durable run, see [openai-agent](../openai-agent/).

## How a turn works

```
client ──POST /conversations/{id}/messages──▶ API service (FastAPI)
                                              1. insert the message (unique per conversation + client_message_id)
                                              2. claim the conversation (one turn at a time)
                                              3. start_task("run_turn", idempotency_key=from the message)
           ◀────────── 202 Accepted ──────────
                                              4. wait for the run's terminal event, then
                                                 mark the message done or failed and release the claim

workflow service
run_turn (retries once)
  ├── load the conversation from Postgres
  ├── Runner.run(support_agent)          ← OpenAI Agents SDK, inside the task
  │     ├── lookup_order, get_account_status   (read only)
  │     └── open_refund_request                 (writes, idempotent)
  └── insert the reply (at most one per message)

client ──GET /conversations/{id}/messages──▶ reads the reply when the message is "done"
```

`api.py` is the web service, `workflow.py` is the workflow service, and `db.py` and `schema.sql` are shared. Both services deploy from this one folder.

## Prerequisites

- Python 3.11+
- A local Postgres (for example `brew install postgresql`)
- The [Render CLI](https://render.com/docs/cli)
- An [OpenAI API key](https://platform.openai.com/api-keys)
- For the deployed API: a [Render API key](https://render.com/docs/api-keys) with **Workflows: Read** and **Run workflow tasks: Run** permissions

## Run locally

```bash
pip install -r requirements.txt
createdb ai_chat_turns
cp .env.example .env
# Edit .env: set OPENAI_API_KEY and DATABASE_URL.
```

Start the local task server. It loads `.env` when it starts:

```bash
render workflows dev -- python workflow.py
```

In a second terminal, start the API. `RENDER_USE_LOCAL_DEV=true` points its Render client at the local task server, so it needs no Render API key. The API creates the tables when it starts:

```bash
RENDER_USE_LOCAL_DEV=true python -m uvicorn api:app --env-file .env --port 8000
```

In a third terminal, chat. `chat.py` opens a conversation from the first ticket in `tickets.json` and sends a follow-up:

```bash
python chat.py
```

Or call the API yourself:

```bash
curl -X POST localhost:8000/conversations/demo/messages \
  -H 'Content-Type: application/json' \
  -d '{"client_message_id": "m-1", "content": "Where is order ORD-2003?"}'
curl localhost:8000/conversations/demo/messages
```

Sending the same `client_message_id` again returns the stored message instead of starting a second turn. Sending a new message while a turn is running returns `409`.

## Deploy to Render

The [Blueprint](render.yaml) creates the chat API, workflow, and Postgres database and connects both services to the database. The example API accepts messages without authentication. Use a test workspace and sample messages.

Fork this repository. You can deploy the Blueprint from the CLI or Dashboard.

- **CLI** (early access, v2.35.0 or later). Replace `YOUR_FORK_URL` with your fork's Git URL and run `render ea blueprints create --repo YOUR_FORK_URL --path ai-chat-turns/render.yaml`. Review the plan, fill in the [secret values](https://render.com/docs/infrastructure-as-code#providing-secret-values), and run the approval command in the output.
- **Dashboard**. Select **New > Blueprint**, connect your fork, and set **Blueprint Path** to `ai-chat-turns/render.yaml`. Enter the keys, review the three resources, and select **Deploy Blueprint**.

Supply `OPENAI_API_KEY` for the workflow and `RENDER_API_KEY` for the web service. The Render key needs **Workflows: Read** and **Run workflow tasks: Run** permissions.

If you copy the contents of `ai-chat-turns/` to the root of your own repository, remove both `rootDir` entries from the Blueprint before pushing your code. Omit `--path` in the CLI or leave **Blueprint Path** at its default in the Dashboard.

Once the API is live, run the chat client against it:

```bash
API_URL=https://your-web-service.onrender.com python chat.py
```

## Trigger from another service

The web service is the other service. The core of it, from `api.py`:

```python
from render import RenderAsync

render = RenderAsync()  # reads RENDER_API_KEY

run = await render.workflows.start_task(
    f"{SLUG}/run_turn",
    [conversation_id, message_id],
    # Starting the same turn again within 24 hours returns the first run.
    idempotency_key=f"turn:{conversation_id}:{client_message_id}",
)

# Later: one event per run, when it reaches a terminal status.
async for details in render.workflows.task_run_events([run.id]):
    ...
```

## Limits and gotchas

- **A retry reruns the whole turn.** `run_turn` retries once. The reply insert (one reply per message) and the refund tool (one request per conversation and order) are idempotent, so a retry doesn't double either. Any tool that writes needs the same treatment. See [retries](https://render.com/docs/workflows-defining-tasks#retry-settings).
- **Idempotency keys expire after 24 hours.** A turn started again with the same key within 24 hours returns the first run. See [idempotency keys](https://render.com/docs/workflows-running#idempotency-keys).
- **No streaming of partial output.** The events stream sends one event per run, when it reaches a terminal status. To stream tokens, have the task write partial output to your own store and relay it from the web service.
- **Deploys stop the API mid-turn.** Turns keep running on Render. When the API starts again, it finds conversations whose turn was in flight and finishes the bookkeeping. See [deploys](https://render.com/docs/deploys).
- **Arguments are capped at 4 MB.** The task gets IDs and loads the conversation from Postgres, so long chats don't hit the cap. See [limits](https://render.com/docs/workflows-limits).
- **Timeouts apply per attempt.** `timeout_seconds=120` bounds each attempt of `run_turn`.

## Links

- [Render Workflows](https://render.com/docs/workflows)
- [Triggering runs](https://render.com/docs/workflows-running)
- [Local development](https://render.com/docs/workflows-local-development)
- [Workflows SDK for Python](https://render.com/docs/workflows-sdk-python)
- [OpenAI Agents SDK for Python](https://openai.github.io/openai-agents-python/)
