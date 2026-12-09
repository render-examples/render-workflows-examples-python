# Vercel AI SDK on Render Workflows

The Vercel AI SDK example is TypeScript only: the [Vercel AI SDK](https://ai-sdk.dev/docs/introduction) (`ai`, `@ai-sdk/openai`) is a TypeScript/JavaScript library with no Python package.

See [`vercel-ai-sdk` in the TypeScript examples repository](https://github.com/render-examples/render-workflows-examples-ts/tree/main/vercel-ai-sdk). It runs a `ToolLoopAgent` with tools and structured output inside a Render Workflows task and fans it out across a batch of support tickets.

For Python equivalents that run a framework-managed agent loop inside a task, see [openai-agents-sdk](../openai-agents-sdk/) or [claude-agent-sdk](../claude-agent-sdk/). For a durable agent flow where every model call and tool call is its own checkpointed step, see [openai-agent](../openai-agent/).
