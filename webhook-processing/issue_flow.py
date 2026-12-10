from datetime import datetime, timezone

from render import FlowContext, Workflows

app = Workflows()


def processing_time() -> str:
    return datetime.now(timezone.utc).isoformat()


@app.flow
async def summarize_issue(ctx: FlowContext, repo: str, issue: int, action: str) -> dict:
    # Preserve the time we first processed this delivery if the flow replays.
    processed_at = await ctx.step("record-processing-time", processing_time)
    return {"summary": f"{repo}#{issue} {action}", "processed_at": processed_at}


if __name__ == "__main__":
    app.start()
