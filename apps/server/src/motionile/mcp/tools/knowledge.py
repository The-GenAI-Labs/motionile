from motionile.mcp.context import ToolContext
from motionile.mcp.models.knowledge import AddSourceUrlInput, GetSourceInput, ListSourcesInput, SourceItem, SourceList
from motionile.mcp.registry import READ_POLICY, AnyTool, ToolSpec

KNOWLEDGE_WRITE_POLICY = "knowledge.write"


async def list_sources(ctx: ToolContext, args: ListSourcesInput) -> SourceList:
    return await ctx.runtime.backends.knowledge.page(ctx.user_id, args.status, args.cursor, args.limit)


async def get_source(ctx: ToolContext, args: GetSourceInput) -> SourceItem:
    return await ctx.runtime.backends.knowledge.get(ctx.user_id, args.source_id)


async def add_source_url(ctx: ToolContext, args: AddSourceUrlInput) -> SourceItem:
    return await ctx.runtime.backends.knowledge.add_url(ctx.user_id, args.url)


def describe_source(out: SourceItem) -> str:
    return f"Source {out.title or out.uri or out.id} is {out.status}."


def knowledge_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="list_sources",
            title="List knowledge sources",
            description=(
                "Lists the user's knowledge sources (web pages and documents) with their reading status. Use it "
                "to pick sourceIds that ground a video in the user's own material. Free. "
                'Example: {"status": "ready"}.'
            ),
            input_model=ListSourcesInput,
            output_model=SourceList,
            handler=list_sources,
            summarize=lambda out: f"{len(out.sources)} sources.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="get_source",
            title="Get a knowledge source",
            description=(
                "Returns one knowledge source with its status and passage count. Poll it after add_source_url "
                'until status is ready or failed. Free. Example: {"sourceId": "<id>"}.'
            ),
            input_model=GetSourceInput,
            output_model=SourceItem,
            handler=get_source,
            summarize=describe_source,
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="add_source_url",
            title="Add a web page source",
            description=(
                "Adds a public web page to the user's knowledge sources; Motionile reads it in the background and "
                "the status moves to ready. Use it when the user wants a video grounded in a page. Private or "
                "local addresses are refused. File uploads stay in the web app. Free. "
                'Example: {"url": "https://example.com/redis-guide"}.'
            ),
            input_model=AddSourceUrlInput,
            output_model=SourceItem,
            handler=add_source_url,
            summarize=describe_source,
            audit_target=lambda args: ("rag_source_url", args.url[:128]),
            rate_policies=(READ_POLICY, KNOWLEDGE_WRITE_POLICY),
            read_only=False,
            destructive=False,
            idempotent=False,
            open_world=True,
        ),
    ]
