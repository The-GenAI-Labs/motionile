from typing import Final

from motionile.mcp.context import ToolContext
from motionile.mcp.links import skill_uri
from motionile.mcp.models.skills import (
    AuthoringGuide,
    FormatList,
    GetAuthoringGuideInput,
    GetSkillInput,
    ListFormatsInput,
    ListSkillsInput,
    ListStylesInput,
    SkillDocument,
    SkillList,
    StyleList,
)
from motionile.mcp.registry import AnyTool, LinkSpec, ToolSpec

GUIDE_FIELDS: Final = {
    "guide": "guide",
    "runtime_contract": "runtime_contract",
    "storyboard_schema": "storyboard_schema",
    "scene_module_schema": "scene_module_schema",
    "runtime_one_two_contract": "runtime_one_two_contract",
    "scene_module_v2_schema": "scene_module_v2_schema",
    "library_registry": "library_registry",
    "component_catalog": "component_catalog",
    "library_selection": "library_selection",
}


async def list_styles(ctx: ToolContext, _: ListStylesInput) -> StyleList:
    return StyleList(styles=await ctx.runtime.backends.skills.styles(ctx.user_id))


async def list_skills(ctx: ToolContext, args: ListSkillsInput) -> SkillList:
    return await ctx.runtime.backends.skills.skills(ctx.user_id, args.layer, args.cursor, args.limit)


async def list_formats(ctx: ToolContext, _: ListFormatsInput) -> FormatList:
    return await ctx.runtime.backends.skills.formats()


async def get_skill(ctx: ToolContext, args: GetSkillInput) -> SkillDocument:
    return await ctx.runtime.backends.skills.skill(ctx.user_id, args.slug)


async def get_authoring_guide(ctx: ToolContext, args: GetAuthoringGuideInput) -> AuthoringGuide:
    guide = ctx.runtime.backends.skills.authoring_guide()
    if args.section == "all":
        return guide
    keep = GUIDE_FIELDS[args.section]
    return guide.model_copy(update={name: None for name in GUIDE_FIELDS.values() if name != keep})


def skill_links(out: SkillDocument) -> list[LinkSpec]:
    return [LinkSpec(uri=skill_uri(out.slug), name=out.name, mime_type="text/markdown")]


def skills_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="list_styles",
            title="List video styles",
            description=(
                "Lists the visual styles a video can use: Motionile's built-in styles with their colour palette "
                "and the user's own style skills. Use it when the user asks how a video can look or before "
                "choosing the style option of create_video. Free. Example: list_styles with no arguments."
            ),
            input_model=ListStylesInput,
            output_model=StyleList,
            handler=list_styles,
            summarize=lambda out: ", ".join(style.name for style in out.styles) or "No styles.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="list_formats",
            title="List video types",
            description=(
                "Lists the video types Motionile can make, such as an educational explainer, a product demo, a "
                "promo ad, an event invite or a data story, with their allowed durations, default aspects, the "
                "formatFields each needs (none, product, event, data_table or quotes) and whether it is "
                "promotional. Use it before create_video to choose options.videoType and to know which "
                "formatFields to collect from the user. Free. Example: list_formats with no arguments."
            ),
            input_model=ListFormatsInput,
            output_model=FormatList,
            handler=list_formats,
            summarize=lambda out: ", ".join(item.slug for item in out.formats) or "No video types.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="list_skills",
            title="List skills",
            description=(
                "Lists the skills Motionile can apply to a video: the user's own skills and the built-in ones. "
                "Built-in skills are listed by name and description only. Use it to find skill slugs for get_skill "
                'or pinnedSkillIds. Free. Example: {"layer": "visual"}.'
            ),
            input_model=ListSkillsInput,
            output_model=SkillList,
            handler=list_skills,
            summarize=lambda out: f"{len(out.skills)} skills.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="get_skill",
            title="Get a skill",
            description=(
                "Returns one skill by slug. For the user's own skills it returns the full text; for built-in "
                "skills it returns only their public summary, never their instructions. Use it when writing your "
                'own storyboard or scenes in a matching style. Free. Example: {"slug": "minimal-dark"}.'
            ),
            input_model=GetSkillInput,
            output_model=SkillDocument,
            handler=get_skill,
            summarize=lambda out: f"{out.name} ({out.owner} {out.layer} skill).",
            links=skill_links,
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="get_authoring_guide",
            title="Get the authoring guide",
            description=(
                "Returns the guide for writing your own Motionile videos: the runtime@1 and runtime@1.2 contracts, "
                "the storyboard@2, scene-module@1 and scene-module@2 JSON Schemas, the library registry, the "
                "component catalog with prop schemas, a library selection guide, composition rules and a quality "
                "checklist. Use it before validate_storyboard, validate_scenes or render_custom_video. Not needed "
                'for create_video. Free. Example: {"section": "component_catalog"}.'
            ),
            input_model=GetAuthoringGuideInput,
            output_model=AuthoringGuide,
            handler=get_authoring_guide,
            summarize=lambda out: f"Authoring guide for {out.runtime_version}.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
    ]
