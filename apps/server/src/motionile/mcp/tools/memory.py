from motionile.mcp.confirmations import Declined, confirm
from motionile.mcp.context import NeedsInput, ToolContext
from motionile.mcp.models.memory import AddMemoryInput, AddMemoryResult, ListMemoriesInput, MemoryList
from motionile.mcp.registry import READ_POLICY, AnyTool, ToolSpec

MEMORY_WRITE_POLICY = "memory.write"


async def list_memories(ctx: ToolContext, args: ListMemoriesInput) -> MemoryList:
    return await ctx.runtime.backends.memory.active(ctx.user_id, args.kind, args.cursor, args.limit)


async def add_memory(ctx: ToolContext, args: AddMemoryInput) -> AddMemoryResult | NeedsInput:
    memory = ctx.runtime.backends.memory
    if not ctx.client.can_elicit and not ctx.confirmed:
        proposed = await memory.add(ctx.user_id, args.content, args.kind, proposed=True)
        return AddMemoryResult(outcome="proposed", memory=proposed, review_url=ctx.runtime.links.memories)
    decision = await confirm(
        ctx, title="Remember this", message=f'Save this {args.kind} to your Motionile memory: "{args.content}"'
    )
    if isinstance(decision, NeedsInput):
        return decision
    if isinstance(decision, Declined):
        return AddMemoryResult(outcome=decision.action, memory=None, review_url=None)
    saved = await memory.add(ctx.user_id, args.content, args.kind, proposed=False)
    return AddMemoryResult(outcome="saved", memory=saved, review_url=None)


def describe_memory(out: AddMemoryResult) -> str:
    if out.outcome == "proposed":
        return f"Saved as a proposal; the user approves it in Motionile: {out.review_url}"
    if out.outcome == "saved":
        return "Memory saved."
    return f"Nothing was saved ({out.outcome})."


def memory_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="list_memories",
            title="List memories",
            description=(
                "Lists the active memories Motionile uses to personalise videos, such as preferred tone or facts "
                'about the user. Use it when the user asks what Motionile remembers. Free. Example: {"kind": "fact"}.'
            ),
            input_model=ListMemoriesInput,
            output_model=MemoryList,
            handler=list_memories,
            summarize=lambda out: f"{len(out.memories)} active memories.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="add_memory",
            title="Remember something",
            description=(
                "Saves one short preference or fact to the user's Motionile memory. Only call it when the user "
                "explicitly asks Motionile to remember something; never infer memories. The user confirms in the "
                "chat; clients that cannot ask save it as a proposal the user approves in Motionile. Free. "
                'Example: {"content": "Keep narration under 90 seconds", "kind": "preference"}.'
            ),
            input_model=AddMemoryInput,
            output_model=AddMemoryResult,
            handler=add_memory,
            summarize=describe_memory,
            rate_policies=(READ_POLICY, MEMORY_WRITE_POLICY),
            read_only=False,
            destructive=False,
            idempotent=False,
            open_world=False,
            confirmable=True,
        ),
    ]
