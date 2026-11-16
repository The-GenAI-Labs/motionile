from typing import Final

from motionile.engine.studio.ops import AddClipOp, SetClipPropertiesOp
from motionile.mcp.context import ToolContext
from motionile.mcp.models.studio import (
    EditStudioProjectInput,
    EditStudioProjectResult,
    ExportStudioProjectInput,
    GetStudioProjectInput,
    ListStudioProjectsInput,
    StudioExportResult,
    StudioProjectDetail,
    StudioProjectList,
)
from motionile.mcp.registry import READ_POLICY, AnyTool, LinkSpec, ToolSpec
from motionile.mcp.spending import guard_spend, replayed, reservation_hook, run_once

STUDIO_WRITE_POLICY: Final = "studio.write"
STUDIO_EXPORT_POLICY: Final = "studio.export"
SUBMIT_POLICY: Final = "mcp.submit"
EXPORT_REFERENCE: Final = "studio_export"


async def list_studio_projects(ctx: ToolContext, args: ListStudioProjectsInput) -> StudioProjectList:
    return await ctx.runtime.backends.studio.projects(ctx.user_id, args.cursor, args.limit)


async def get_studio_project(ctx: ToolContext, args: GetStudioProjectInput) -> StudioProjectDetail:
    return await ctx.runtime.backends.studio.project(ctx.user_id, args.project_id)


async def edit_studio_project(ctx: ToolContext, args: EditStudioProjectInput) -> EditStudioProjectResult:
    return await ctx.runtime.backends.studio.edit(ctx.user_id, args)


async def export_studio_project(ctx: ToolContext, args: ExportStudioProjectInput) -> StudioExportResult:
    previous = await replayed(ctx, args.idempotency_key, StudioExportResult)
    if previous is not None:
        return previous
    studio = ctx.runtime.backends.studio
    estimate = await studio.estimate(ctx.user_id, args.project_id, args.resolution)
    await guard_spend(ctx, estimate=estimate, max_credits=args.max_credits)
    hook = reservation_hook(ctx, reference_type=EXPORT_REFERENCE)
    return await run_once(
        ctx,
        args.idempotency_key,
        StudioExportResult,
        lambda: studio.export(ctx.user_id, args, on_reserved=hook),
    )


def edited_texts(args: EditStudioProjectInput) -> list[str]:
    texts = [args.summary] if args.summary else []
    for op in args.ops:
        if isinstance(op, AddClipOp) and op.clip.text is not None:
            texts.append(op.clip.text.content)
        elif isinstance(op, SetClipPropertiesOp) and op.text is not None:
            texts.append(op.text.content)
    return texts


def project_target(args: GetStudioProjectInput | EditStudioProjectInput | ExportStudioProjectInput) -> tuple[str, str]:
    return ("studio_project", str(args.project_id))


def project_links(out: StudioProjectDetail) -> list[LinkSpec]:
    return [LinkSpec(uri=out.web_url, name=out.name, description="Open the project in Motionile Studio")]


def edited_links(out: EditStudioProjectResult) -> list[LinkSpec]:
    return project_links(out.project)


def export_links(out: StudioExportResult) -> list[LinkSpec]:
    return [LinkSpec(uri=out.web_url, name="Studio export", description="Follow the export in Motionile Studio")]


def studio_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="list_studio_projects",
            title="List Studio projects",
            description=(
                "Lists the user's Motionile Studio projects (timeline editor projects), newest first, with their "
                "version and length. Use it to find a project before reading or editing it; it is not for generated "
                'videos, which list_videos returns. Free. Example: {"limit": 10}.'
            ),
            input_model=ListStudioProjectsInput,
            output_model=StudioProjectList,
            handler=list_studio_projects,
            summarize=lambda out: f"{len(out.projects)} Studio projects.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="get_studio_project",
            title="Get a Studio project",
            description=(
                "Returns one Studio project: its studio-timeline@1 document (tracks and clips with ids and times in "
                "milliseconds), its media with transcript status, recent exports and the version to send as "
                "baseVersion when editing. Use it before edit_studio_project or to check an export. Free. "
                'Example: {"projectId": "0190b5b2-8c1e-7d6a-9f3e-2b1c4d5e6f70"}.'
            ),
            input_model=GetStudioProjectInput,
            output_model=StudioProjectDetail,
            handler=get_studio_project,
            summarize=lambda out: f"Studio project {out.name}, version {out.version}, {out.duration_ms} ms.",
            links=project_links,
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="edit_studio_project",
            title="Edit a Studio project",
            description=(
                "Applies timeline operations to a Studio project as one revision that is applied completely or not "
                "at all: clip operations (add, move, trim, split, delete, ripple delete, properties, transitions), "
                "track operations, captions from the transcript and project settings, as listed in the ops schema. "
                "The user can undo the revision in Motionile. Send the version from get_studio_project as "
                "baseVersion; a stale version is refused. Do not use it to make new videos. Free. "
                'Example: {"projectId": "0190b5b2-8c1e-7d6a-9f3e-2b1c4d5e6f70", "baseVersion": 4, '
                '"ops": [{"op": "set_project", "aspect": "9:16"}], "summary": "Vertical"}.'
            ),
            input_model=EditStudioProjectInput,
            output_model=EditStudioProjectResult,
            handler=edit_studio_project,
            summarize=lambda out: f"Saved revision {out.revision_number}; the project is at version {out.version}.",
            links=edited_links,
            audit_target=project_target,
            rate_policies=(READ_POLICY, STUDIO_WRITE_POLICY),
            screened_texts=edited_texts,
            read_only=False,
            destructive=False,
            idempotent=False,
            open_world=False,
        ),
        ToolSpec(
            name="export_studio_project",
            title="Export a Studio project",
            description=(
                "Renders the current timeline of a Studio project to an MP4 signed with content credentials. Use it "
                "when the user asks to export or render their edit; poll get_studio_project for the export status. "
                "Spends credits: a base fee plus a per-second rate that depends on the resolution, checked against "
                "maxCredits and the daily limit before anything is reserved; repeat the idempotencyKey to get the "
                "same export back. "
                'Example: {"projectId": "0190b5b2-8c1e-7d6a-9f3e-2b1c4d5e6f70", "resolution": "1080p", '
                '"maxCredits": 20, "idempotencyKey": "export-launch-film-1"}.'
            ),
            input_model=ExportStudioProjectInput,
            output_model=StudioExportResult,
            handler=export_studio_project,
            summarize=lambda out: f"Export {out.export_id} queued; {out.credits_reserved} credits reserved.",
            links=export_links,
            audit_target=project_target,
            rate_policies=(READ_POLICY, SUBMIT_POLICY, STUDIO_EXPORT_POLICY),
            read_only=False,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
    ]
