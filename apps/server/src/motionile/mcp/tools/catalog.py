from motionile.mcp.context import ToolContext
from motionile.mcp.models.catalog import (
    CategoryTree,
    GetTopicInput,
    ListCategoriesInput,
    SearchTopicsInput,
    TopicDetail,
    TopicSearchResults,
)
from motionile.mcp.registry import AnyTool, ToolSpec


async def list_categories(ctx: ToolContext, _: ListCategoriesInput) -> CategoryTree:
    return await ctx.runtime.backends.catalog.tree()


async def search_topics(ctx: ToolContext, args: SearchTopicsInput) -> TopicSearchResults:
    return TopicSearchResults(topics=await ctx.runtime.backends.catalog.search(args.query, args.limit))


async def get_topic(ctx: ToolContext, args: GetTopicInput) -> TopicDetail:
    return await ctx.runtime.backends.catalog.topic(args.category, args.subcategory, args.topic)


def catalog_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="list_categories",
            title="List topic categories",
            description=(
                "Returns Motionile's catalog of explainer topics as a tree of categories and subcategories. "
                "Use it to browse what subjects Motionile covers before searching. Do not use it to find a "
                "specific topic; use search_topics. Free. Example: list_categories with no arguments."
            ),
            input_model=ListCategoriesInput,
            output_model=CategoryTree,
            handler=list_categories,
            summarize=lambda out: f"{len(out.categories)} categories.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="search_topics",
            title="Search catalog topics",
            description=(
                "Searches the topic catalog by words and returns matching topics with their category path, "
                "difficulty and suggested duration. Use it when the user names a subject, then pass the path to "
                "get_topic or the topic ID to create_video. Not a web search. Free. "
                'Example: {"query": "redis caching"}.'
            ),
            input_model=SearchTopicsInput,
            output_model=TopicSearchResults,
            handler=search_topics,
            summarize=lambda out: f"{len(out.topics)} topics found.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="get_topic",
            title="Get a topic",
            description=(
                "Returns one catalog topic by its category, subcategory and topic slugs: summary, difficulty, "
                "suggested duration, skill hints and related topics. Use it after search_topics to check a topic "
                'before creating a video. Free. Example: {"category": "computing", "subcategory": "databases", '
                '"topic": "redis-caching"}.'
            ),
            input_model=GetTopicInput,
            output_model=TopicDetail,
            handler=get_topic,
            summarize=lambda out: f"{out.topic.title}: {out.topic.summary or 'no summary'}",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
    ]
