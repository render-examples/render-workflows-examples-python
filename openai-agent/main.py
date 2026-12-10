"""
OpenAI Agent Durable Flow Example

A customer support agent built on the OpenAI Responses API with the plain
`openai` package and Render Workflows Flows + Steps (`@app.flow` + `ctx.step`).

Why a Flow here:
- Every model call and every tool call runs as a checkpointed `ctx.step`.
- If the worker crashes or a later round hits a transient OpenAI error,
  completed rounds and tool results replay from checkpoints without re-calling
  OpenAI or repeating earlier side effects.
- Read-only tools and OpenAI calls configure explicit per-step retries, while
  `process_refund` keeps 0 retries and uses a business idempotency key
  (`refund:<order_id>`). Note: `_processed_refunds` below is an in-process demo
  stub; in production, back the key with a database unique constraint or a
  payment-provider `Idempotency-Key` header (see `../idempotent-side-effects/`).

Contrast with `openai-agents-sdk` / `claude-agent-sdk`: use a Flow when you
control the loop and want each LLM/tool call checkpointed; use a Task when an
external agent framework manages the loop and you fan out one task per ticket.
"""

import json
import logging
import os
from datetime import datetime, timezone

from render import FlowContext, Retry, Workflows
from render.workflows import StepError

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

_openai_import_error = None

try:
    from openai import APIStatusError, AsyncOpenAI
except ImportError as e:
    _openai_import_error = e
    logger.warning("OpenAI package not installed. Install with: pip install openai")

# Read the model from the environment so a retired model is a config change,
# not a code change.
DEFAULT_MODEL = os.getenv("OPENAI_MODEL", "gpt-6.2-sol")

# Inline steps default to 0 retries. Configure retries explicitly for external
# API calls and read-only lookups; leave side effects like refunds at 0 retries.
API_RETRY = Retry(max_retries=3, wait_duration_ms=2000, backoff_scaling=2.0)
TOOL_RETRY = Retry(max_retries=2, wait_duration_ms=1000, backoff_scaling=2.0)

app = Workflows()

# In-process demo guard. Because a replay on a new container starts with an
# empty dict, production side effects must back this key with a database unique
# constraint or a payment provider's Idempotency-Key header (e.g. Stripe);
# see ../idempotent-side-effects/ for a Postgres-backed example.
_processed_refunds: dict[str, dict] = {}


def create_openai_client() -> "AsyncOpenAI":
    """Create a fresh OpenAI client with SDK retries disabled so Render controls retries."""
    if _openai_import_error:
        raise ImportError(
            "OpenAI package not installed. Install with: pip install openai"
        ) from _openai_import_error

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError(
            "OPENAI_API_KEY environment variable not set. "
            "Please set it in your Render environment variables."
        )

    return AsyncOpenAI(api_key=api_key, max_retries=0)


# ============================================================================
# Plain Tool Step Functions (run inline via ctx.step)
# ============================================================================


def get_order_status(order_id: str) -> dict:
    """Tool: Look up order status by order ID."""
    logger.info("[TOOL] Looking up order status for: %s", order_id)

    mock_orders = {
        "ORD-001": {
            "status": "shipped",
            "tracking": "1Z999AA1234567890",
            "eta": "2024-10-15",
        },
        "ORD-002": {"status": "processing", "tracking": None, "eta": "2024-10-12"},
        "ORD-003": {
            "status": "delivered",
            "tracking": "1Z999AA9876543210",
            "eta": "2024-10-08",
        },
    }

    if order_id in mock_orders:
        result = mock_orders[order_id]
        logger.info("[TOOL] Order %s found: %s", order_id, result["status"])
        return {"success": True, "order_id": order_id, **result}

    logger.warning("[TOOL] Order %s not found", order_id)
    return {"success": False, "order_id": order_id, "error": "Order not found"}


def process_refund(order_id: str, reason: str, idempotency_key: str) -> dict:
    """Tool: Process a refund with a business idempotency key.

    In production, pass `idempotency_key` to your payment provider (such as
    Stripe's `Idempotency-Key` header) or guard with a unique DB constraint so
    an at-least-once replay after a crash can never refund the same order twice.
    """
    logger.info(
        "[TOOL] Processing refund for order %s (key=%s, reason=%s)",
        order_id,
        idempotency_key,
        reason,
    )

    if idempotency_key in _processed_refunds:
        logger.info("[TOOL] Reusing recorded refund for key %s", idempotency_key)
        return {**_processed_refunds[idempotency_key], "already_processed": True}

    now = datetime.now(timezone.utc)
    refund_id = f"REF-{order_id}-{now.strftime('%Y%m%d%H%M%S')}"
    result = {
        "success": True,
        "refund_id": refund_id,
        "idempotency_key": idempotency_key,
        "order_id": order_id,
        "reason": reason,
        "amount": 99.99,
        "processed_at": now.isoformat(),
    }
    _processed_refunds[idempotency_key] = result
    logger.info("[TOOL] Refund processed: %s", refund_id)
    return result


def search_knowledge_base(query: str) -> dict:
    """Tool: Search the support knowledge base for help articles."""
    logger.info("[TOOL] Searching knowledge base: %s", query)

    knowledge = {
        "shipping": {
            "title": "Shipping Policy",
            "content": "We offer free shipping on orders over $50. Standard shipping takes 3-5 business days. Express shipping is available for $15 and takes 1-2 business days.",
        },
        "returns": {
            "title": "Return Policy",
            "content": "We accept returns within 30 days of purchase. Items must be unused and in original packaging. Refunds are processed within 5-7 business days.",
        },
        "warranty": {
            "title": "Warranty Information",
            "content": "All products come with a 1-year manufacturer warranty. Extended warranties are available for purchase.",
        },
    }

    query_lower = query.lower()
    matches = [
        article
        for key, article in knowledge.items()
        if key in query_lower
        or any(word in article["content"].lower() for word in query_lower.split())
    ]

    logger.info("[TOOL] Found %d knowledge base articles", len(matches))
    return {"success": True, "query": query, "results": matches, "count": len(matches)}


# ============================================================================
# OpenAI Responses API Step Function
# ============================================================================

TOOLS = [
    {
        "type": "function",
        "name": "get_order_status",
        "description": "Look up the status of a customer order by order ID",
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order ID (e.g., ORD-001)",
                }
            },
            "required": ["order_id"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "process_refund",
        "description": "Process a refund for an order",
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order ID to refund",
                },
                "reason": {
                    "type": "string",
                    "description": "Reason for the refund",
                },
            },
            "required": ["order_id", "reason"],
            "additionalProperties": False,
        },
    },
    {
        "type": "function",
        "name": "search_knowledge_base",
        "description": "Search the knowledge base for help articles and information",
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The search query"}
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
]

SYSTEM_PROMPT = (
    "You are a helpful customer support agent. You can look up order "
    "status, process refunds, and search the knowledge base for information. "
    "Be polite, professional, and helpful. Use tools when necessary to "
    "assist the customer."
)

MAX_TOOL_ROUNDS = 5

# Permanent OpenAI API errors (unknown model, bad key, invalid input) are
# returned as structured results instead of raised so the step isn't retried.
PERMANENT_ERROR_STATUSES = {400, 401, 403, 404, 422}


async def call_llm_with_tools(
    input_items: list[dict],
    tools: list[dict],
    model: str = DEFAULT_MODEL,
) -> dict:
    """Call the OpenAI Responses API with tool definitions."""
    logger.info("[AGENT] Calling %s with %d tools available", model, len(tools))

    try:
        client = create_openai_client()
    except (ImportError, ValueError) as e:
        logger.error("[AGENT] Not retrying: %s", e)
        return {"error": {"status": None, "message": str(e)}}

    try:
        response = await client.responses.create(
            model=model,
            instructions=SYSTEM_PROMPT,
            input=input_items,
            tools=tools,
        )
    except APIStatusError as e:
        if e.status_code in PERMANENT_ERROR_STATUSES:
            logger.error("[AGENT] OpenAI error %s, not retrying: %s", e.status_code, e.message)
            return {"error": {"status": e.status_code, "message": e.message}}
        raise
    finally:
        await client.close()

    output_items = [item.model_dump(exclude_none=True) for item in response.output]
    tool_calls = [
        {
            "call_id": item["call_id"],
            "name": item["name"],
            "arguments": item["arguments"],
        }
        for item in output_items
        if item["type"] == "function_call"
    ]
    if tool_calls:
        logger.info("[AGENT] Model requested %d tool calls", len(tool_calls))

    return {
        "output_text": response.output_text,
        "tool_calls": tool_calls,
        "output_items": output_items,
    }


# ============================================================================
# Shared Durable Agent Turn Loop (invoked from Flows; no nested flows)
# ============================================================================


async def _run_tool_step(
    ctx: FlowContext,
    step_name: str,
    tool_name: str,
    arguments: dict,
) -> dict:
    """Execute one requested tool as a checkpointed step inside the current flow."""
    try:
        if tool_name == "get_order_status":
            return await ctx.step(
                step_name,
                get_order_status,
                arguments.get("order_id", ""),
                retry=TOOL_RETRY,
            )
        if tool_name == "process_refund":
            order_id = arguments.get("order_id", "")
            reason = arguments.get("reason", "")
            # Side-effect step: 0 retries (the default) + deterministic business key.
            return await ctx.step(
                step_name,
                process_refund,
                order_id,
                reason,
                f"refund:{order_id}",
            )
        if tool_name == "search_knowledge_base":
            return await ctx.step(
                step_name,
                search_knowledge_base,
                arguments.get("query", ""),
                retry=TOOL_RETRY,
            )
        logger.error("[AGENT] Unknown tool requested: %s", tool_name)
        return {"error": f"Unknown tool: {tool_name}"}
    except StepError as error:
        logger.error("[AGENT] Tool step %s failed: %s", step_name, error)
        return {"error": str(error)}


async def _run_agent_turn(
    ctx: FlowContext,
    user_message: str,
    conversation_history: list[dict],
    turn_prefix: str = "",
) -> dict:
    """Run one model -> tools -> model loop with every call checkpointed via ctx.step."""
    if not isinstance(user_message, str):
        return {
            "success": False,
            "error": f"user_message must be a string, got {type(user_message).__name__}",
            "response": "I'm sorry, there was an error processing your message. Please try again.",
        }

    input_items = conversation_history + [{"role": "user", "content": user_message}]
    tool_results: list[dict] = []

    for round_num in range(1, MAX_TOOL_ROUNDS + 1):
        llm_response = await ctx.step(
            f"{turn_prefix}llm_round_{round_num}",
            call_llm_with_tools,
            input_items,
            TOOLS,
            retry=API_RETRY,
        )

        if "error" in llm_response:
            return {
                "response": None,
                "error": llm_response["error"],
                "conversation_history": conversation_history,
                "tool_calls": tool_results,
            }

        if not llm_response["tool_calls"]:
            reply = llm_response["output_text"]
            break

        logger.info(
            "[AGENT TURN] %sround %d: executing %d tool calls",
            turn_prefix,
            round_num,
            len(llm_response["tool_calls"]),
        )

        input_items = input_items + llm_response["output_items"]
        for idx, call in enumerate(llm_response["tool_calls"], 1):
            tool_name = call["name"]
            step_name = f"{turn_prefix}tool_{round_num}_{idx}_{tool_name}"
            try:
                tool_args = json.loads(call["arguments"]) if call["arguments"] else {}
                if not isinstance(tool_args, dict):
                    raise ValueError("tool arguments must be a JSON object")
            except (json.JSONDecodeError, ValueError) as exc:
                logger.warning("[AGENT TURN] Malformed arguments for %s: %s", tool_name, exc)
                result = {"error": f"Invalid tool arguments: {exc}"}
            else:
                result = await _run_tool_step(ctx, step_name, tool_name, tool_args)
            tool_results.append({"tool": tool_name, "result": result})
            input_items.append(
                {
                    "type": "function_call_output",
                    "call_id": call["call_id"],
                    "output": json.dumps(result),
                }
            )
    else:
        logger.warning("[AGENT TURN] Stopped after %d tool rounds", MAX_TOOL_ROUNDS)
        reply = (
            "Sorry, I couldn't finish that request. "
            "Please try again or contact support."
        )

    return {
        "response": reply,
        "conversation_history": conversation_history
        + [
            {"role": "user", "content": user_message},
            {"role": "assistant", "content": reply},
        ],
        "tool_calls": tool_results,
    }


# ============================================================================
# Durable Flows
# ============================================================================


@app.flow
async def agent_turn(
    ctx: FlowContext,
    user_message: str,
    conversation_history: list[dict] | None = None,
) -> dict:
    """Durable single-turn support agent flow."""
    logger.info("[AGENT TURN] flow_run_id=%s starting turn", ctx.metadata.flow_run_id)
    return await _run_agent_turn(ctx, user_message, conversation_history or [])


@app.flow
async def multi_turn_conversation(ctx: FlowContext, *messages: str) -> dict:
    """Durable multi-turn conversation flow.

    All turns run inside one flow with unique per-turn step names so every
    model call and tool call across the conversation is checkpointed and
    replayable without nesting flows.
    """
    messages_list = list(messages)
    logger.info(
        "[CONVERSATION] flow_run_id=%s starting %d-turn conversation",
        ctx.metadata.flow_run_id,
        len(messages_list),
    )

    conversation_history: list[dict] = []
    responses: list[dict] = []

    for i, user_message in enumerate(messages_list, 1):
        logger.info("[CONVERSATION] Turn %d/%d", i, len(messages_list))
        turn_result = await _run_agent_turn(
            ctx,
            user_message,
            conversation_history,
            turn_prefix=f"turn_{i}_",
        )

        turn = {
            "turn": i,
            "user": user_message,
            "assistant": turn_result["response"],
            "tool_calls": turn_result.get("tool_calls", []),
        }

        if "error" in turn_result:
            turn["error"] = turn_result["error"]
            responses.append(turn)
            logger.error("[CONVERSATION] Stopping after turn %d: %s", i, turn_result["error"])
            break

        responses.append(turn)
        conversation_history = turn_result["conversation_history"]

    return {
        "turns": responses,
        "total_turns": len(responses),
        "conversation_history": conversation_history,
    }


if __name__ == "__main__":
    app.start()
