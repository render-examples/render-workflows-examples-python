# Render Workflow Examples (Python)

A curated collection of production-ready workflow examples demonstrating various use cases for Render Workflows. Each example is self-contained, deployment-ready, and showcases different patterns and capabilities.

## Overview

These examples demonstrate how to build robust, scalable workflows using Render's Python SDK. All examples follow best practices for production deployments and include comprehensive documentation.

Render Workflows support both Python and TypeScript. This repo contains Python examples using the `render` package, deployed as Workflow services on Render.

## Choosing Between Flows and Tasks

Render Workflows provides two complementary primitives:

- **Flows (`@app.flow` + `ctx.step` + `ctx.sleep`)** — Default choice for multi-step orchestration, agent loops, sagas, retries across external APIs, and durable timed waits (`5s` to `30d` with zero compute cost while sleeping). Every `ctx.step` result is checkpointed so replays skip finished work.
- **Tasks (`@app.task` + `ctx.run`)** — Best for standalone background jobs, heavy/isolated compute plans (`2c-4g`, `4c-16g`, `8c-32g`, Docker, sandboxes), and parallel fan-out via `asyncio.gather(ctx.run(...))`.
- **Hybrid (`Flow + Task`)** — Combine both with `await ctx.invoke(task, ...)` when a durable Flow needs isolated compute or parallel fan-out (see [`data-pipeline`](./data-pipeline/) and [`research-agent`](./research-agent/)).

## Examples

> **Recommended zero-key starting points:**
> 1. [**Hello World**](./hello-world/) — First Flow, checkpointed Steps, `ctx.invoke`, and Task fan-out basics
> 2. [**Research Agent**](./research-agent/) — Full Flow tour: `ctx.step`, `ctx.sleep`, `ctx.invoke`, and catchable `StepError` fallback
> 3. [**Order Saga**](./order-saga/) — Crash replay and compensating steps (rollback in reverse order)

### Quick Comparison

| Example | Primitive | Use Case | Key Patterns | Extra Dependencies |
|---------|-----------|----------|--------------|-------------------|
| [**Hello World**](./hello-world/) | `Flow + Task` | Learn workflow basics with Flows, Steps, and Tasks | Durable flow (`@app.flow`), `ctx.step`, `ctx.invoke`, per-step retries, parallel `ctx.run` fan-out | None |
| [**Research Agent**](./research-agent/) | `Flow + Task` | Zero-key research flow combining steps, sleep, and task invocation | `@app.flow`, `ctx.step`, `ctx.sleep`, `ctx.invoke` to an isolated `@app.task`, catchable `StepError` fallback | None |
| [**Order Saga**](./order-saga/) | `Flow` | Checkout that refunds and releases stock when a later step fails | Flows with checkpointed steps, replay after a crash, compensating steps, idempotency keys | None |
| [**User Onboarding**](./user-onboarding/) | `Flow` | Zero-key multi-day onboarding drip with durable timers | `@app.flow`, `ctx.sleep` (`5s`–`30d`, zero compute while sleeping), `start_flow` idempotency, `cancel_flow_run` | None |
| [**ETL Job**](./etl-job/) | `Flow` | Process CSV data with validation and statistics as a durable flow | `@app.flow`, 3 checkpointed `ctx.step` stages, per-step retries, catchable `StepError` | None |
| [**OpenAI Agent Loop**](./openai-agent/) | `Flow` | Customer support agent whose loop runs as a durable flow | `@app.flow`, checkpointed `ctx.step` per LLM & tool call, idempotent refund key, `StepError` handling | `openai` |
| [**Voice Pipeline**](./voice-pipeline/) | `Flow` | Answer a recorded voice message with STT, an LLM and TTS as a durable flow | `@app.flow` with checkpointed `ctx.step` stages (`transcribe`, `reply`, `synthesize`), per-step retries, `run_flow` client | `openai` |
| [**Idempotent Side Effects**](./idempotent-side-effects/) | `Flow` | Retry an LLM step or crash mid-flow without repeating a refund credit | `@app.flow` with separate `ctx.step` stages, business idempotency keys, Postgres `ON CONFLICT DO NOTHING`, injected post-write failure | `openai`, `psycopg` |
| [**Batch Enrichment**](./batch-enrichment/) | `Flow` | Enrich every row of a CSV through the OpenAI Batch API | Durable flow with `ctx.sleep` between status checks, idempotent submit, validated results joined by row ID | `openai`, `pydantic` |
| [**Postgres Backfill**](./postgres-backfill/) | `Flow` | Fill a new column across a large Postgres table, resumably | Flows with one checkpointed step per chunk, per-step retries, idempotent keyset writes, resume after a failed run | `psycopg` |
| [**File Analyzer**](./file-analyzer/) | `Flow` | Two-service FastAPI gateway triggering a durable CSV analysis Flow | Web API → Flow Client SDK (`run_flow`, `start_flow`, `get_flow_run`), `render.yaml` Blueprint, 4 checkpointed `ctx.step` stages | `fastapi`, `uvicorn` |
| [**Data Pipeline**](./data-pipeline/) | `Flow + Task` | Multi-source customer analytics hybrid Flow + Task pipeline | `@app.flow` + `ctx.invoke` to parallel `ctx.run` extraction task, checkpointed `ctx.step` transform & aggregate | `httpx` |
| [**File Processing**](./file-processing/) | `Task` | Import help center documents from CSV, JSON, and text files | Parallel fan-out with `ctx.run` + `asyncio.gather()`, multi-format handling, aggregation | None |
| [**OpenAI Agents SDK**](./openai-agents-sdk/) | `Task` | Support-ticket triage agent with handoffs | Agents SDK inside a task, fan-out per ticket, typed results, retry only the model task | `openai-agents` |
| [**Claude Agent SDK**](./claude-agent-sdk/) | `Task` | Support-ticket triage agent with custom tools | Agent SDK inside a task, in-process MCP tools, structured output, fan-out per ticket, retry only the model task | `claude-agent-sdk` |
| [**Sandbox Fan-out**](./sandbox-fanout/) | `Task` | Run untrusted jobs in parallel, one Render Sandbox per job | Sandboxes from a task, deny-all networking, retry in a new sandbox, capped fan-out, cleanup in `finally` | None (`render` only) |
| [**Batch OCR**](./batch-ocr/) | `Task` | OCR over many scanned PDFs with Tesseract and Poppler | Docker-based workflow service, per-task compute plans (`2c-4g`), fan-out in chunks, error classification | `httpx`, Tesseract, Poppler |
| [**Web Service API**](./web-service-api/) | `Task` | The smallest correct web service in front of a workflow | Start a task from an API and return 202, idempotency keys, read status and result by run ID, 400 for bad input | `fastapi`, `uvicorn` |
| [**Browser Screenshots**](./browser-screenshots/) | `Task` | Check many web pages with headless Chromium | Playwright on the native runtime, fan-out with a concurrency cap, retries per URL, small outputs | `playwright` |
| [**Monte Carlo**](./monte-carlo/) | `Task` | Price an option with tens of millions of simulated paths | Fan-out across `8c-32g` task runs, a process pool per run, reproducible seeds, map-reduce with a confidence interval | `numpy` |
| [**Content Moderation**](./content-moderation/) | `Task` | Moderate user posts (text and images): approve, flag for review, or reject | Fan-out per post with a concurrency cap, retries on the API calls only, policy decisions and permanent errors returned as results | `openai`, `httpx2` |
| [**Webhook Processing**](./webhook-processing/) | `Task` | Receive GitHub webhooks and process each delivery exactly once | Signature verification, fast ack, starting tasks from a web service, dedupe by delivery ID, retries, replay | `fastapi`, `uvicorn`, `psycopg` |
| [**Product Image Import**](./product-image-import/) | `Task` | Bulk-import product images from URLs | Fan-out per image with a concurrency cap, Pillow variants (WebP/AVIF) and blurhash, vision-model alt text with structured output | `pillow`, `blurhash`, `openai` |
| [**ffmpeg Transcode**](./ffmpeg-transcode/) | `Task` | Video to HLS renditions and thumbnails | ffmpeg from the native runtime, per-task compute plan (`4c-16g`), long timeouts, retry only the transcode task | None |
| [**PDF Extraction**](./pdf-extraction/) | `Task` | Extract invoice fields from text-layer PDFs with an LLM | Structured Outputs with page numbers, bounded re-prompts, exceptions for review, idempotency keys, Postgres upsert | `openai`, `pypdf`, `psycopg` |
| [**AI Chat Turns**](./ai-chat-turns/) | `Task` | Chat app where each turn is a workflow task | Start a task from a web service, one turn per conversation, idempotency keys, finishing turns after a restart | `openai-agents`, `fastapi`, `psycopg` |
| [**LLM Evals**](./llm-evals/) | `Task` | Compare OpenAI and Anthropic models with an LLM judge | Fan-out per model × case, per-provider concurrency cap, structured judge verdicts, scorecard | `openai`, `anthropic` |
| [**Pi coding agent**](./pi-agent/) | `Task` (TS only) | Coding agent that fixes a support ticket in a cloned repo | TypeScript only: Pi's SDK has no Python package. Points to the TypeScript example | None |
| [**Vercel AI SDK**](./vercel-ai-sdk/) | `Task` (TS only) | Support-ticket triage agent built with the Vercel AI SDK | TypeScript only: Vercel AI SDK has no Python package. Points to the TypeScript example | None |

### 1. Hello World

The simplest possible workflow — learn the fundamentals of durable Flows, checkpointed Steps, and Tasks.

- Durable `@app.flow` (`hello_flow`) chaining `ctx.step` calls and `ctx.invoke`
- Per-step `Retry` policy with catchable `StepError` handling
- Registered `@app.task` (`calculate_square`) invoked from a flow or run standalone
- Parallel task fan-out (`sum_squares`) with `ctx.run` and `asyncio.gather`

If you're new to Render Workflows, start here. No CSV files, no APIs, no databases — just pure workflow patterns.

[View Hello World Example →](./hello-world/)

### 2. ETL Job

Durable 3-stage Extract, Transform, Load flow — process customer signup data from CSV files with checkpointed steps and per-step retries.

- `@app.flow` (`run_etl_pipeline`) chaining `extract_csv` → `transform_records` → `load_statistics`
- Explicit per-step `Retry` policies so a failing stage retries without re-extracting
- In-process batch validation with valid/invalid record tracking
- Catchable `StepError` handling preserving earlier stage results

[View ETL Job Example →](./etl-job/)

### 3. OpenAI Agent Loop

Durable customer support agent built on the OpenAI Responses API where every model call and tool call is a checkpointed `ctx.step`.

- `@app.flow` (`agent_turn` and `multi_turn_conversation`) with checkpointed LLM rounds and tool steps
- Read-only tools and OpenAI calls retry transient failures; `process_refund` keeps 0 retries with a business idempotency key
- Catchable `StepError` handling for failed tool steps
- Integration with the OpenAI Responses API (model set by `OPENAI_MODEL`)

[View OpenAI Agent Loop Example →](./openai-agent/)

### 4. File Processing

Import FAQ rows, CMS articles, and text guides into a single collection. Start with three files, then use the 24-file manifest to inspect overlapping child runs.

[View File Processing Example →](./file-processing/)

### 5. Data Pipeline

Hybrid Flow + Task customer analytics pipeline — combines a durable `@app.flow` with parallel multi-source extraction via `ctx.invoke`.

- `ctx.invoke(extract_all_sources)` fans out `fetch_user_data`, `fetch_transaction_data`, and `fetch_engagement_data` in parallel via `ctx.run` + `asyncio.gather`
- Checkpointed `ctx.step("transform_and_enrich")` computes per-user metrics and geo enrichment
- Checkpointed `ctx.step("aggregate_insights")` computes revenue, segment, and engagement insights

[View Data Pipeline Example →](./data-pipeline/)

### 6. File Analyzer

Two-service Web API + durable Flow architecture — a FastAPI gateway triggers the `analyze_file` Flow remotely via `RenderAsync` (`run_flow`, `start_flow`, `get_flow_run`), deployed together with a `render.yaml` Blueprint.

- Two-service architecture: Workflow service (`@app.flow`) + API service (`RenderAsync` Client SDK)
- 4 checkpointed `ctx.step` stages: `parse_csv_data` → `calculate_statistics` → `identify_trends` → `generate_insights`
- Sync (`POST /analyze`) and async 202 + poll (`POST /analyze/async`, `GET /runs/{flow_run_id}`) endpoints with idempotency keys
- `render.yaml` Blueprint deploying both services and auto-wiring `WORKFLOW_SERVICE_SLUG`

[View File Analyzer Example →](./file-analyzer/)

### 7. OpenAI Agents SDK

Run an agent built with the OpenAI Agents SDK as a workflow task: a support-ticket triage agent that hands off to Billing or Technical Support.

- Agents SDK agent with tools and handoffs, running inside one task run
- Typed agent output returned as JSON-safe task results
- One task run per ticket with `ctx.run` and `asyncio.gather`
- Errors a retry can't fix returned as results instead of raised

The SDK runs the agent loop inside a single task. Compare with OpenAI Agent, where every model call and tool call is its own checkpointed step inside a durable flow.

[View OpenAI Agents SDK Example →](./openai-agents-sdk/)

### 8. Sandbox Fan-out

Run untrusted code safely — a batch of jobs, each a Python script and an input CSV, runs in parallel with one Render Sandbox per job.

- Create, use, and terminate sandboxes from a workflow task with the Render SDK
- Copy a job's files into a sandbox and its result back out
- Block all outbound network access for untrusted code
- Raise on a nonzero exit code so Render retries the job in a new sandbox
- Cap how many sandboxes run at once, and keep failed jobs in the batch summary

[View Sandbox Fan-out Example →](./sandbox-fanout/)

### 9. Batch OCR

Read the text out of many scanned PDFs, one task run per document, on a workflow service that builds from a Dockerfile.

- Docker-based workflow service with Tesseract and Poppler installed
- Orchestrator on `flex`, OCR task on `2c-4g`
- Documents passed by reference (a URL or a file name), never as bytes
- Bad input returned as a failed result, killed processes and network errors raised so Render retries them

[View Batch OCR Example →](./batch-ocr/)

### 10. Voice Pipeline

Answer a recorded voice message inside a durable flow: speech-to-text, a support agent's reply, and text-to-speech, each running as a checkpointed `ctx.step`.

- `@app.flow` (`handle_voice_message`) chaining `transcribe`, `reply`, and `synthesize` via `ctx.step`
- Per-step retry policies so a failed text-to-speech call retries only `synthesize` without re-calling STT or the LLM
- Completed stages replay from checkpoints after worker restarts
- A sample voice message and a `run_flow` client script that saves the spoken reply

[View Voice Pipeline Example →](./voice-pipeline/)

### 11. Web Service API

The smallest correct way to put a web service in front of a workflow: a FastAPI service starts a task and reports its status. The task builds a report from bundled data, so it needs no API keys.

- `POST /jobs` starts the task with a client-supplied idempotency key and returns 202 with the run ID
- `GET /jobs/{run_id}` returns the run's status and result, or 404
- Bad input gets a 400 and never becomes a task run
- No database: Render keeps results for 30 days

[View Web Service API Example →](./web-service-api/)

### 12. Idempotent Side Effects

A durable refund flow (`@app.flow` + `ctx.step`) that drafts its decision with OpenAI and issues a refund credit in Postgres exactly once, even when `issue_credit` fails right after writing and retries.

- `draft_refund` and `issue_credit` are separate checkpointed `ctx.step` calls with independent retries
- The idempotency key comes from the account and order, guarding at-least-once replays and retries
- Postgres `INSERT ... ON CONFLICT DO NOTHING` on that key, plus the same key for providers like Stripe
- A switch that fails `issue_credit` once right after the write so you can watch the step retry skip it

[View Idempotent Side Effects Example →](./idempotent-side-effects/)

### 13. Order Saga

A checkout built as a flow: reserve inventory, charge the payment, create the shipment, and undo the finished steps in reverse when a later one fails for good.

- `@app.flow` and `ctx.step`, with each step's result checkpointed
- A simulated crash after the charge: Render replays the flow and the finished steps aren't run again
- Compensating steps (refund, release) that run newest first, after a declined card or a carrier outage
- Idempotency keys on every call that changes something, and on the flow run

The payment and shipping services are in-process fakes, so it runs with no accounts or keys.

[View Order Saga Example →](./order-saga/)

### 14. Browser Screenshots

Check many web pages with headless Chromium: one task run per URL records the status code, title, load time, console errors and broken images, and takes a screenshot.

- Playwright's headless Chromium installed at build time into the project, no Docker image
- One task run per URL, with a concurrency cap in code (Render has no per-task cap)
- Retries per URL for timeouts and 5xx; bad URLs and unknown hosts come back as results
- Small outputs back (a 320 px JPEG thumbnail per page); shows where a real app would upload full screenshots to object storage

[View Browser Screenshots Example →](./browser-screenshots/)

### 15. Monte Carlo

Price an Asian call option by simulating tens of millions of price paths with numpy, fanned out across 8 CPU / 32 GB task runs.

- The chunk task on `8c-32g`, using all 8 CPUs through a process pool; the orchestrator on `flex`
- Reproducible seeds per block of paths, so a fanned-out run and a single run return the same price
- Map-reduce over task runs into a price with a 95% confidence interval and a Black-Scholes check
- Measured on Render: 50 million paths in 198 s on one `flex` run, 13.4 s across four `8c-32g` runs
- Safe retries on the pure, deterministic chunk task; none on the fan-out

[View Monte Carlo Example →](./monte-carlo/)

### 16. Content Moderation

Moderate user-generated posts with the OpenAI moderation endpoint: each post runs in its own task run, a two-threshold policy approves, flags for review, or rejects it, and flagged posts get a short note for the human reviewer.

- One task run per post with `ctx.run` and `asyncio.gather`, capped by a semaphore
- Retries on the tasks that call OpenAI or download images; the fan-out task doesn't retry
- Policy decisions and errors a retry can't fix (missing image, unknown model) returned as results
- A conditional second step: only flagged posts get a reviewer note from a chat model

[View Content Moderation Example →](./content-moderation/)

### 17. Webhook Processing

A GitHub webhook receiver that answers in milliseconds and leaves the work to a workflow task.

- Verifies `X-Hub-Signature-256` against the raw body
- Stores each delivery in Postgres and starts a task with only the delivery ID
- A redelivery of a processed delivery is a no-op, and a retried task can't apply a delivery twice
- Replays deliveries that were stored but never processed

It needs Postgres. Locally, a script sends signed test deliveries; once deployed, GitHub sends real ones.

[View Webhook Processing Example →](./webhook-processing/)

### 18. Product Image Import

Import product images from a list of URLs: resized JPEG, WebP and AVIF variants, a blurhash placeholder, and alt text from an OpenAI vision model.

- One `process_image` and one `generate_alt_text` task run per image, fanned out with a concurrency cap
- Pillow on Render's native runtime, no Docker image
- Retries on the tasks that download or call the model, none on the fan-out
- Bad URLs and files that aren't images come back as failed rows in the manifest
- Small outputs only (variant sizes, blurhash, a tiny thumbnail); shows where a real app would upload variants to object storage

[View Product Image Import Example →](./product-image-import/)

### 19. ffmpeg Transcode

Turn source videos into HLS renditions (720p, 480p, 360p) and thumbnails with ffmpeg, one task run per video.

- ffmpeg and ffprobe from Render's native runtime, no Docker image
- The transcode task on `4c-16g` with a 3-hour timeout; the fan-out task on `flex`
- Retries on the transcode task only, none on the fan-out
- Videos in by URL, small outputs back (base64 thumbnails, rendition sizes); shows where a real app would upload to object storage

[View ffmpeg Transcode Example →](./ffmpeg-transcode/)

### 20. Postgres Backfill

Fill a new column across a large Postgres table in keyset chunks, as a flow where every chunk is a checkpointed step.

- One `ctx.step` per chunk, so finished chunks are recorded and never redone by a retry or replay
- Per-step retries: a failed chunk retries on its own
- Idempotent writes (`WHERE new_column IS NULL`), so a chunk that runs twice writes nothing the second time
- Progress in a Postgres table, and resuming a run that stopped partway from its last committed chunk

[View Postgres Backfill Example →](./postgres-backfill/)

### 21. PDF Extraction

Extract structured invoice fields from text-layer PDFs with an LLM inside a task, and save the results to Postgres.

- Text layer read page by page with `pypdf`, from a URL or a bundled file
- OpenAI Structured Outputs where every field carries the page it came from
- Bounded re-prompts inside the task when the answer fails validation
- Missing required fields and totals that don't add up returned as exceptions for review
- A client that starts one run per document with an idempotency key and upserts each result into Postgres

[View PDF Extraction Example →](./pdf-extraction/)

### 22. Pi coding agent (TypeScript only)

Run the Pi coding agent inside a workflow task: clone a repository, fix the bug behind a support ticket, and return the change as a patch or a pushed branch.

Pi's SDK runs in Node.js and has no Python package, so this example lives in the TypeScript examples repository. The folder here points to it.

[View Pi coding agent Example →](./pi-agent/)

### 23. Claude Agent SDK

Run an agent built with the Claude Agent SDK as a workflow task: a support-ticket triage agent that checks orders and accounts with custom tools and returns a structured resolution.

- Agent SDK agent with custom tools from an in-process MCP server, running inside one task run
- Structured output returned as JSON-safe task results
- A temporary working directory per run, and no built-in tools
- One task run per ticket with `ctx.run` and `asyncio.gather`
- Errors a retry can't fix returned as results instead of raised

The SDK runs the agent loop inside a single task. Compare with OpenAI Agent, where every model call and tool call is its own checkpointed step inside a durable flow.

[View Claude Agent SDK Example →](./claude-agent-sdk/)

### 24. AI Chat Turns

A chat app where each turn of a conversation runs as a workflow task: a FastAPI service stores messages in Postgres, a task writes each reply, and the API learns when the reply is ready.

- Web service starts a task per turn and returns 202 right away
- One turn at a time per conversation, enforced in Postgres
- Idempotency keys on the task run and on the agent's write tool
- Turns in flight when the API restarts still get recorded

[View AI Chat Turns Example →](./ai-chat-turns/)

### 25. LLM Evals

Compare models on the same dataset: every model answers every support ticket in its own task run, an LLM judge grades each answer, and a parent task returns a scorecard per model.

- One task run per model × case with `ctx.run` and `asyncio.gather`
- A semaphore per provider caps model calls in flight, to stay under rate limits
- Structured outputs from both OpenAI and Anthropic, including the judge's verdict
- Retries on the model-calling tasks only; errors a retry can't fix returned as results

[View LLM Evals Example →](./llm-evals/)

### 26. Batch Enrichment

Enrich every row of a CSV (industry, size bucket, one-line summary) through the OpenAI Batch API, at half the price of normal API calls, using a durable flow with `ctx.sleep`.

- `@app.flow` with checkpointed `ctx.step` stages (`submit_batch`, `check_batch_N`, `collect_results`)
- Durable `ctx.sleep` between status checks so compute is released completely while waiting
- An idempotent submit: a retry or rerun reuses the batch instead of paying twice
- Every answer validated with Pydantic and joined back to its row, with failed rows reported

[View Batch Enrichment Example →](./batch-enrichment/)

### 27. Research Agent

A zero-key flagship starter combining every core Flows + Steps primitive in one minimal workflow.

- `@app.flow` (`research_agent`) chaining `ctx.step`, `ctx.sleep("10s")`, and `ctx.invoke`
- Isolated `@app.task` (`analyze_sources`) invoked on its own compute with its own retry policy
- Catchable `StepError` fallback (`fallback_analysis`) when the analysis task exhausts retries
- Client script supporting both `RENDER_USE_LOCAL_DEV=true` and deployed `run_flow`

[View Research Agent Example →](./research-agent/)

### 28. User Onboarding

A zero-key durable onboarding drip demonstrating multi-day `ctx.sleep` timers with zero compute cost while sleeping.

- `@app.flow` (`onboard_user`) chaining `create_workspace` → `send_welcome_email` → `ctx.sleep` → `check_activation` → `send_nudge_email` → `ctx.sleep` → `notify_cs_team`
- Configurable delays (`"15s"` locally; `"3d"` / `"4d"` in production, up to `"30d"`)
- `client.py` demonstrating `start_flow` idempotency, inspecting `sleeping`/`suspended` status, and canceling a sleeping run with `cancel_flow_run`

[View User Onboarding Example →](./user-onboarding/)

### 29. Vercel AI SDK (TypeScript only)

Run a tool-calling agent built with the Vercel AI SDK inside a workflow task. The Vercel AI SDK has no Python package, so this folder links to the TypeScript example.

[View Vercel AI SDK Example →](./vercel-ai-sdk/)
