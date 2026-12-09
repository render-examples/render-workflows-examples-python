# Voice pipeline on Render Workflows

Answer a recorded voice message with speech-to-text, an LLM reply, and text-to-speech inside a single durable Render Workflows **Flow** (`@app.flow` + `ctx.step`).

## What it shows

- A three-stage durable flow (`handle_voice_message`) where `transcribe`, `reply`, and `synthesize` each run as a checkpointed inline step (`ctx.step`)
- Per-step retry policies (`OPENAI_RETRY`) so a transient text-to-speech failure retries only `synthesize` without re-calling STT or the LLM
- Crash replay: if the worker restarts mid-run, completed steps return their recorded results without re-calling OpenAI
- Returning errors a retry can't fix (empty audio, unknown model, missing API key) as results instead of raising
- Triggering the deployed flow via `render.workflows.run_flow` (and supporting `RENDER_USE_LOCAL_DEV=true` for local testing)

This is a batch pipeline: one recorded message in, one spoken reply out. It suits voicemail, async voice notes, and call follow-ups, not live back-and-forth conversation.

## Flow structure

```
handle_voice_message (@app.flow)
  ├── ctx.step("transcribe")  speech-to-text   OPENAI_STT_MODEL  (retries: 2)
  ├── ctx.step("reply")       support answer   OPENAI_MODEL      (retries: 2)
  └── ctx.step("synthesize")  text-to-speech   OPENAI_TTS_MODEL  (retries: 2)
```

The support agent answers from the same orders and accounts as the [openai-agents-sdk](../openai-agents-sdk/) example. `sample-call.mp3` is a caller asking about ticket TCK-1001 from `tickets.json`.

## Prerequisites

- Python 3.11+
- The [Render CLI](https://render.com/docs/cli) (v2.37.0+ for local durable flows)
- An [OpenAI API key](https://platform.openai.com/api-keys)

## Run locally

```bash
pip install -r requirements.txt
cp .env.example .env
# Edit .env and set OPENAI_API_KEY. The model variables have working defaults.
```

Start the local dev server. It loads `.env` when it starts:

```bash
render workflows dev -- python main.py
```

In another terminal, verify the flow is registered and send the sample voice message through the pipeline:

```bash
render workflows flows list --local
RENDER_USE_LOCAL_DEV=true python client.py
```

The client prints the transcript and the reply, and saves the spoken reply to `reply.mp3`. Pass a path to send your own recording: `RENDER_USE_LOCAL_DEV=true python client.py my-message.wav`.

### Models

| Variable | Default | Step |
|---|---|---|
| `OPENAI_STT_MODEL` | `gpt-transcribe` | `transcribe`, with the [Transcriptions API](https://developers.openai.com/api/docs/guides/speech-to-text) |
| `OPENAI_MODEL` | `gpt-6.2-sol` | `reply`, with the Responses API |
| `OPENAI_TTS_MODEL` | `gpt-audio-1.5` | `synthesize`, with [audio output from Chat Completions](https://developers.openai.com/api/docs/guides/audio-chat-completions) |
| `OPENAI_TTS_VOICE` | `marin` | `synthesize` |

`synthesize` doesn't use OpenAI's `/v1/audio/speech` endpoint because every model it serves is deprecated and shuts down on January 6, 2027 (see OpenAI's [deprecations](https://developers.openai.com/api/docs/deprecations)). `gpt-audio-1.5` is a conversational model, so the step hands it the text as a script to read and tells it not to reply.

## Deploy to Render

1. Push this folder to a Git repository Render can access.
2. In the Render Dashboard, click **New > Workflow** and connect the repository.
3. Set these fields:

   | Field | Value |
   |---|---|
   | Language | Python |
   | Root Directory | `voice-pipeline` (leave empty if this folder is the repository root) |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `python main.py` |
   | Region | Any |
   | Environment variables | `OPENAI_API_KEY`, and optionally `OPENAI_MODEL`, `OPENAI_STT_MODEL`, `OPENAI_TTS_MODEL`, `OPENAI_TTS_VOICE` |

## Trigger from another service

`client.py` sends a recording to `handle_voice_message` using `run_flow` and saves the spoken reply:

```bash
export RENDER_API_KEY=your-render-api-key
export WORKFLOW_SLUG=your-workflow-slug   # defaults to voice-pipeline
python client.py
```

The core of it:

```python
from render import Render

render = Render()  # reads RENDER_API_KEY

run = render.workflows.run_flow(
    f"{SLUG}/handle_voice_message", [base64.b64encode(audio).decode(), "mp3"]
)
result = run.results[0]
print(result["transcript"], result["reply"])
pathlib.Path("reply.mp3").write_bytes(base64.b64decode(result["audio_base64"]))
```

`run_flow` waits for the run to finish and raises `FlowRunError` on failure or cancellation. To start a flow and poll later, use `start_flow` + `get_flow_run`.

## Limits and gotchas

- **Audio rides in the flow input and step results.** Keep raw audio under 2.5 MB (about 2.5 minutes of 128 kbps MP3). For longer recordings or sensitive audio, store the file in object storage and pass a reference between steps instead of raw base64 bytes.
- **Per-step retries bill only the retrying step.** Each step retries up to twice (`OPENAI_RETRY`), while completed earlier steps are checkpointed and never re-run on replay.
- **Errors a retry can't fix are returned, not raised.** Empty/unreadable audio, unsupported format, missing `OPENAI_API_KEY`, or OpenAI 400/401/403/404/422 come back as `{"error": ...}`. Transient network errors or 429/5xx raise so the step retries.

## Links

- [Render Workflows](https://render.com/docs/workflows)
- [Defining flows](https://render.com/docs/workflows-defining-flows)
- [Workflows SDK for Python](https://render.com/docs/workflows-sdk-python)
- [OpenAI speech to text](https://developers.openai.com/api/docs/guides/speech-to-text)
- [OpenAI audio in Chat Completions](https://developers.openai.com/api/docs/guides/audio-chat-completions)
