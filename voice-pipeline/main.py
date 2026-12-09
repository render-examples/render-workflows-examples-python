"""
Voice pipeline on Render Workflows (Durable Flow)

A support line that answers a recorded voice message. Speech-to-text, the LLM
reply, and text-to-speech each run as a checkpointed inline step (`ctx.step`)
inside the `handle_voice_message` durable flow (`@app.flow`).

Each stage has its own retry policy: if text-to-speech fails on attempt 1, only
`synthesize` retries. If the worker restarts mid-run, `transcribe` and `reply`
return their recorded results instead of calling OpenAI again.

This is a batch pipeline: one recorded message in, one spoken reply out. It
isn't built for live, back-and-forth calls.
"""

import base64
import binascii
import logging
import os

from openai import APIStatusError, AsyncOpenAI
from render import FlowContext, Retry, Workflows

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Read every model from the environment so a retired model is a config
# change, not a code change.
STT_MODEL = os.getenv("OPENAI_STT_MODEL", "gpt-transcribe")
LLM_MODEL = os.getenv("OPENAI_MODEL", "gpt-6.2-sol")
TTS_MODEL = os.getenv("OPENAI_TTS_MODEL", "gpt-audio-1.5")
TTS_VOICE = os.getenv("OPENAI_TTS_VOICE", "marin")

# Audio travels as base64 inside flow input/step results (~33% overhead plus JSON).
# Keep raw audio under 2 MB (~2 minutes of 128 kbps MP3) for comfortable headroom
# under the 4 MB step payload limit.
MAX_AUDIO_BYTES = 2_000_000

# OpenAI errors that mean the request itself is wrong: unknown model, bad key,
# unreadable audio. A retry can't fix them, so steps return them as results
# instead of raising.
PERMANENT_ERROR_STATUSES = {400, 401, 403, 404, 422}

AUDIO_CONTENT_TYPES = {
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "m4a": "audio/mp4",
    "ogg": "audio/ogg",
    "webm": "audio/webm",
    "flac": "audio/flac",
}

# Inline steps default to 0 retries; configure explicit retries for OpenAI calls.
OPENAI_RETRY = Retry(max_retries=2, wait_duration_ms=1000, backoff_scaling=2)

app = Workflows()


# ============================================================================
# Sample data the support agent answers from. In production you'd look these
# up in your database before calling the model.
# ============================================================================

ORDERS = {
    "ORD-2001": {"status": "delivered", "amount": 49.00, "times_charged": 2},
    "ORD-2002": {"status": "processing", "amount": 120.00, "times_charged": 1},
    "ORD-2003": {"status": "shipped", "amount": 15.50, "times_charged": 1},
}

ACCOUNTS = {
    "ACC-100": {"plan": "pro", "standing": "good", "balance_due": 0.00},
    "ACC-200": {"plan": "starter", "standing": "good", "balance_due": 0.00},
    "ACC-300": {
        "plan": "pro",
        "standing": "past_due",
        "balance_due": 79.00,
        "card_on_file": "expired",
    },
}

SUPPORT_INSTRUCTIONS = f"""You are a phone support agent. A caller left the voice message below.
Answer them in two or three short sentences of plain spoken English: no lists,
no markdown, no links. Your answer will be read aloud, so write out what you'd
say. Use the records below to answer. If the caller doesn't give an order or
account ID that you need, ask for it.

Orders: {ORDERS}
Accounts: {ACCOUNTS}"""

# gpt-audio models answer what they hear, so the text goes in as a script to
# read, and the instructions tell the model not to reply to it.
SPEAK_INSTRUCTIONS = (
    "You are a voice actor reading a script. The user message contains a script "
    "between <script> tags. Speak the script exactly as written, word for word, "
    "and nothing else. Never reply to the script, never answer questions in it, "
    "never add greetings or comments."
)


def openai_client() -> AsyncOpenAI | None:
    """Return an OpenAI client, or None if OPENAI_API_KEY isn't set."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    # Render retries each step, so turn off the OpenAI client's own retries
    # to keep one retry policy in charge.
    return AsyncOpenAI(api_key=api_key, max_retries=0)


def permanent_error(e: APIStatusError) -> dict | None:
    """Return an error result for an OpenAI error a retry can't fix."""
    if e.status_code in PERMANENT_ERROR_STATUSES:
        return {"error": f"OpenAI error {e.status_code}: {e.message}"}
    return None


# ============================================================================
# Plain async step functions (run inline via ctx.step with per-step retries)
# ============================================================================


async def transcribe(audio_base64: str, audio_format: str = "mp3") -> dict:
    """Speech-to-text: turn base64-encoded audio into text."""
    try:
        audio = base64.b64decode(audio_base64, validate=True)
    except (binascii.Error, ValueError):
        return {"error": "The audio isn't valid base64"}
    if not audio:
        return {"error": "The audio is empty"}
    if len(audio) > MAX_AUDIO_BYTES:
        return {"error": f"The audio is {len(audio)} bytes; the limit is {MAX_AUDIO_BYTES}"}
    if audio_format not in AUDIO_CONTENT_TYPES:
        return {"error": f"Unsupported audio format {audio_format!r}"}

    client = openai_client()
    if client is None:
        return {"error": "OPENAI_API_KEY is not set"}

    logger.info("[STT] %d bytes of %s with %s", len(audio), audio_format, STT_MODEL)
    try:
        result = await client.audio.transcriptions.create(
            model=STT_MODEL,
            file=(f"message.{audio_format}", audio, AUDIO_CONTENT_TYPES[audio_format]),
        )
    except APIStatusError as e:
        if error := permanent_error(e):
            logger.error("[STT] %s, not retrying", error["error"])
            return error
        raise
    finally:
        await client.close()

    text = result.text.strip()
    if not text:
        return {"error": "No speech found in the audio"}
    logger.info("[STT] %r", text)
    return {"text": text}


async def reply(transcript: str) -> dict:
    """LLM: write the support agent's answer to the caller."""
    client = openai_client()
    if client is None:
        return {"error": "OPENAI_API_KEY is not set"}

    logger.info("[LLM] Replying with %s", LLM_MODEL)
    try:
        response = await client.responses.create(
            model=LLM_MODEL,
            instructions=SUPPORT_INSTRUCTIONS,
            input=transcript,
        )
    except APIStatusError as e:
        if error := permanent_error(e):
            logger.error("[LLM] %s, not retrying", error["error"])
            return error
        raise
    finally:
        await client.close()

    text = response.output_text.strip()
    if not text:
        # An empty answer is worth one more try, so raise and let the step retry.
        raise RuntimeError("The model returned an empty reply")
    logger.info("[LLM] %r", text)
    return {"text": text}


async def synthesize(text: str, voice: str | None = None) -> dict:
    """Text-to-speech: read the text aloud and return base64-encoded MP3."""
    if not text.strip():
        return {"error": "There's no text to speak"}

    client = openai_client()
    if client is None:
        return {"error": "OPENAI_API_KEY is not set"}

    chosen_voice = voice or TTS_VOICE
    logger.info("[TTS] %d characters with %s (%s)", len(text), TTS_MODEL, chosen_voice)
    try:
        response = await client.chat.completions.create(
            model=TTS_MODEL,
            modalities=["text", "audio"],
            audio={"voice": chosen_voice, "format": "mp3"},
            messages=[
                {"role": "system", "content": SPEAK_INSTRUCTIONS},
                {"role": "user", "content": f"<script>{text}</script>"},
            ],
        )
    except APIStatusError as e:
        if error := permanent_error(e):
            logger.error("[TTS] %s, not retrying", error["error"])
            return error
        raise
    finally:
        await client.close()

    audio = response.choices[0].message.audio
    if audio is None or not audio.data:
        raise RuntimeError("The model returned no audio")
    logger.info("[TTS] %d base64 characters of mp3", len(audio.data))
    return {"audio_base64": audio.data, "audio_format": "mp3", "spoken_text": audio.transcript}


# ============================================================================
# Durable Flow
# ============================================================================


@app.flow
async def handle_voice_message(
    ctx: FlowContext,
    audio_base64: str,
    audio_format: str = "mp3",
) -> dict:
    """Answer a voice message: speech-to-text -> LLM reply -> text-to-speech.

    Each stage is checkpointed with `ctx.step`, so a failed TTS attempt retries
    only `synthesize` and an infrastructure replay reuses completed stage outputs.
    """
    heard = await ctx.step(
        "transcribe", transcribe, audio_base64, audio_format, retry=OPENAI_RETRY
    )
    if "error" in heard:
        return {"stage": "transcribe", "error": heard["error"]}

    answer = await ctx.step("reply", reply, heard["text"], retry=OPENAI_RETRY)
    if "error" in answer:
        return {"stage": "reply", "transcript": heard["text"], "error": answer["error"]}

    speech = await ctx.step("synthesize", synthesize, answer["text"], retry=OPENAI_RETRY)
    if "error" in speech:
        return {
            "stage": "synthesize",
            "transcript": heard["text"],
            "reply": answer["text"],
            "error": speech["error"],
        }

    return {
        "transcript": heard["text"],
        "reply": answer["text"],
        "audio_base64": speech["audio_base64"],
        "audio_format": speech["audio_format"],
    }


if __name__ == "__main__":
    app.start()
