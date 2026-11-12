from motionile.mcp.context import ToolContext
from motionile.mcp.models.brand import BrandProfileList, ListBrandProfilesInput
from motionile.mcp.registry import AnyTool, LinkSpec, ToolSpec


async def list_brand_profiles(ctx: ToolContext, args: ListBrandProfilesInput) -> BrandProfileList:
    return await ctx.runtime.backends.brand.profiles(ctx.user_id, args.cursor, args.limit)


def describe_profiles(out: BrandProfileList) -> str:
    if not out.profiles:
        return f"No brand profiles. Create one in Motionile: {out.manage_url}"
    default = next((profile.name for profile in out.profiles if profile.is_default), None)
    suffix = f"; {default} is the default" if default is not None else ""
    return f"{len(out.profiles)} brand profiles{suffix}."


def brand_links(out: BrandProfileList) -> list[LinkSpec]:
    return [LinkSpec(uri=out.manage_url, name="Brand profiles", mime_type="text/html")]


def brand_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="list_brand_profiles",
            title="List brand profiles",
            description=(
                "Lists the user's brand profiles: name, colours, fonts, tone, audience, default hashtags and "
                "whether the logo intro, end card and watermark are on. Use it to choose options.brandProfileId "
                "for create_video and estimate; without it the default profile applies, and useBrand false makes "
                "a video without a brand. Creating or editing profiles and uploading logos happen in the web app. "
                "Free. Example: list_brand_profiles with no arguments."
            ),
            input_model=ListBrandProfilesInput,
            output_model=BrandProfileList,
            handler=list_brand_profiles,
            summarize=describe_profiles,
            links=brand_links,
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
    ]
