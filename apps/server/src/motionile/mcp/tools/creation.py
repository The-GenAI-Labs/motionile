import math
from typing import Final

from motionile.engine.ai.formats import fields_text
from motionile.engine.ai.storyboard_v3 import MediaSelection, StoryboardV3
from motionile.mcp.context import ToolContext
from motionile.mcp.errors import FieldProblem, ToolFailed, ToolFailure
from motionile.mcp.models.creation import (
    ApproveStoryboardInput,
    CreateVideoInput,
    GetStoryboardInput,
    RegenerateStoryboardInput,
    RenderCustomVideoInput,
    ReviseVideoInput,
    ScenesReport,
    StoryboardDetail,
    StoryboardReport,
    UpdateStoryboardInput,
    ValidateScenesInput,
    ValidateStoryboardInput,
    VideoJob,
)
from motionile.mcp.registry import READ_POLICY, SUBMIT_POLICY, AnyTool, LinkSpec, ToolSpec, marked_texts
from motionile.mcp.spending import guard_spend, replayed, reservation_hook, run_once
from motionile.mcp.ui.resources import STORYBOARD_REVIEW_URI, VIDEO_CARD_URI
from motionile.modules.generation import (
    CreateQuoteRequest,
    CustomQuoteOptions,
    CustomQuoteRequest,
    ReviseQuoteRequest,
)

JOB_REFERENCE: Final = "job"
JOBS_CREATE_POLICY: Final = "jobs.create"
JOBS_WRITE_POLICY: Final = "jobs.write"
VALIDATE_POLICY: Final = "mcp.validate"
VALIDATE_SCENES_POLICY: Final = "mcp.validate_scenes"
REQUEST_TARGET: Final = "mcp_request"
MILLISECONDS: Final = 1000
SPENDING_POLICIES: Final = (READ_POLICY, SUBMIT_POLICY, JOBS_CREATE_POLICY)
UPLOAD_SELECTION: Final = "upload"

type SelectionKey = tuple[str, str]


def creation_texts(args: CreateVideoInput) -> list[str]:
    texts = marked_texts(args)
    fields = args.options.format_fields
    if fields is not None:
        texts.append(fields_text(fields))
    return texts


def upload_selections(storyboard: StoryboardV3 | None) -> dict[SelectionKey, MediaSelection]:
    if storyboard is None:
        return {}
    return {
        (scene_id, request.id): request.selection
        for scene_id, request in storyboard.media_requests
        if request.selection.kind == UPLOAD_SELECTION
    }


def new_uploads(current: StoryboardV3 | None, edited: StoryboardV3) -> list[FieldProblem]:
    kept = upload_selections(current)
    problems: list[FieldProblem] = []
    for position, scene in enumerate(edited.scenes):
        for index, request in enumerate(scene.media_requests):
            selection = request.selection
            if selection.kind != UPLOAD_SELECTION or kept.get((scene.id, request.id)) == selection:
                continue
            problems.append(
                FieldProblem(
                    field=f"arguments.content.scenes.{position}.mediaRequests.{index}.selection",
                    message="Uploads are chosen in the web app; keep an existing upload or pick auto, stock or none.",
                    code="media_upload_not_supported",
                )
            )
    return problems


async def create_video(ctx: ToolContext, args: CreateVideoInput) -> VideoJob:
    previous = await replayed(ctx, args.idempotency_key, VideoJob)
    if previous is not None:
        return previous
    backends = ctx.runtime.backends
    quote = await backends.account.quote(ctx.user_id, CreateQuoteRequest(kind="create", options=args.options))
    await guard_spend(ctx, estimate=quote.credits, max_credits=args.max_credits)
    hook = reservation_hook(ctx, reference_type=JOB_REFERENCE)
    return await run_once(
        ctx,
        args.idempotency_key,
        VideoJob,
        lambda: backends.creation.create(ctx.principal, args, on_reserved=hook),
    )


def custom_quote(args: RenderCustomVideoInput) -> CustomQuoteRequest:
    storyboard = args.storyboard
    return CustomQuoteRequest(
        kind="custom",
        options=CustomQuoteOptions(
            duration_seconds=math.ceil(storyboard.target_duration_ms / MILLISECONDS),
            aspects=list(storyboard.aspects),
            voice_id=args.options.voice_id,
            auto_repair=args.options.auto_repair,
        ),
    )


async def render_custom_video(ctx: ToolContext, args: RenderCustomVideoInput) -> VideoJob:
    previous = await replayed(ctx, args.idempotency_key, VideoJob)
    if previous is not None:
        return previous
    backends = ctx.runtime.backends
    quote = await backends.account.quote(ctx.user_id, custom_quote(args))
    await guard_spend(ctx, estimate=quote.credits, max_credits=args.max_credits)
    hook = reservation_hook(ctx, reference_type=JOB_REFERENCE)
    return await run_once(
        ctx,
        args.idempotency_key,
        VideoJob,
        lambda: backends.creation.render_custom(ctx.principal, args, on_reserved=hook),
    )


async def revise_video(ctx: ToolContext, args: ReviseVideoInput) -> VideoJob:
    previous = await replayed(ctx, args.idempotency_key, VideoJob)
    if previous is not None:
        return previous
    backends = ctx.runtime.backends
    quote = await backends.account.quote(
        ctx.user_id, ReviseQuoteRequest(kind="revise", parent_job_id=args.video_id, options=args.options)
    )
    await guard_spend(ctx, estimate=quote.credits, max_credits=args.max_credits)
    hook = reservation_hook(ctx, reference_type=JOB_REFERENCE)
    return await run_once(
        ctx,
        args.idempotency_key,
        VideoJob,
        lambda: backends.creation.revise(ctx.principal, args, on_reserved=hook),
    )


async def get_storyboard(ctx: ToolContext, args: GetStoryboardInput) -> StoryboardDetail:
    return await ctx.runtime.backends.creation.storyboard(ctx.user_id, args.video_id)


async def update_storyboard(ctx: ToolContext, args: UpdateStoryboardInput) -> StoryboardDetail:
    creation = ctx.runtime.backends.creation
    if isinstance(args.content, StoryboardV3):
        current = (await creation.storyboard(ctx.user_id, args.video_id)).content
        problems = new_uploads(current if isinstance(current, StoryboardV3) else None, args.content)
        if problems:
            raise ToolFailed(
                ToolFailure(
                    code="validation_failed",
                    message="Media uploads are not possible over MCP. Nothing was saved.",
                    next_step=ctx.runtime.links.video(args.video_id),
                    reason="media_upload_not_supported",
                    field_errors=tuple(problems),
                )
            )
    return await creation.update_storyboard(ctx.user_id, args)


async def regenerate_storyboard(ctx: ToolContext, args: RegenerateStoryboardInput) -> VideoJob:
    return await ctx.runtime.backends.creation.regenerate_storyboard(ctx.user_id, args)


async def approve_storyboard(ctx: ToolContext, args: ApproveStoryboardInput) -> VideoJob:
    return await ctx.runtime.backends.creation.approve_storyboard(ctx.user_id, args)


async def validate_storyboard(ctx: ToolContext, args: ValidateStoryboardInput) -> StoryboardReport:
    return await ctx.runtime.backends.creation.validate_storyboard(ctx.user_id, args)


async def validate_scenes(ctx: ToolContext, args: ValidateScenesInput) -> ScenesReport:
    return await ctx.runtime.backends.creation.validate_scenes(ctx.user_id, args)


def job_links(out: VideoJob) -> list[LinkSpec]:
    return [
        LinkSpec(uri=out.resource_uri, name="Video status", mime_type="application/json"),
        LinkSpec(uri=out.web_url, name=out.title, description="Open in Motionile", mime_type="text/html"),
    ]


def storyboard_links(out: StoryboardDetail) -> list[LinkSpec]:
    return [LinkSpec(uri=out.web_url, name="Review in Motionile", mime_type="text/html")]


def describe_job(out: VideoJob) -> str:
    return f'Video {out.id} "{out.title}" is {out.status}; {out.reserved_credits} credits reserved. {out.next_step}'


def describe_storyboard(out: StoryboardDetail) -> str:
    state = "approved" if out.approved else ("editable" if out.editable else "read-only")
    issues = f", {len(out.issues)} issues" if out.issues else ""
    return f"Storyboard version {out.version} with {len(out.scenes)} scenes, {out.total_seconds:g} s, {state}{issues}."


def describe_storyboard_report(out: StoryboardReport) -> str:
    verdict = "valid" if out.valid else f"invalid with {len(out.errors)} errors"
    return f"Storyboard {verdict}, about {out.estimated_duration_seconds:g} s of narration. {out.next_step}"


def describe_scenes_report(out: ScenesReport) -> str:
    verdict = "valid" if out.valid else f"invalid ({len(out.errors)} errors)"
    return f"Scenes {verdict}; sandbox {out.sandbox.outcome}. {out.next_step}"


def request_target(args: CreateVideoInput | RenderCustomVideoInput) -> tuple[str, str]:
    return (REQUEST_TARGET, args.idempotency_key)


def parent_target(args: ReviseVideoInput) -> tuple[str, str]:
    return (JOB_REFERENCE, str(args.video_id))


def storyboard_target(
    args: UpdateStoryboardInput | RegenerateStoryboardInput | ApproveStoryboardInput,
) -> tuple[str, str]:
    return (JOB_REFERENCE, str(args.video_id))


def motionile_ai_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="create_video",
            title="Create a video with Motionile AI",
            description=(
                "Makes a narrated, animated explainer video (10 seconds to 2 minutes) with Motionile AI: Motionile "
                "plans the storyboard, writes and repairs the scenes, narrates and renders. This is the default way "
                "to make a video and gives the best quality; use render_custom_video only when you want to write the "
                "storyboard and scene code yourself. Pass topicId (from search_topics) or query, and options: "
                "durationSeconds, aspects, style, voiceId, language, reviewStoryboard, sourceIds, webSearch, "
                "pinnedSkillIds, musicTrackId, subtitles, burnInSubtitles, showSourcesCard, videoType (from "
                "list_formats; the default is an educational explainer), formatFields (the product, event, table or "
                "quotes the video type needs), brandProfileId (from list_brand_profiles; the user's default brand "
                "applies when omitted, useBrand false turns it off) and media (auto adds stock and generated scene "
                "images, stock_only uses licensed stock only, none uses neither). Promotional types state only "
                "facts the user gave or cited sources support. Spends credits, more with media auto: call estimate "
                "with the same options, tell the user the cost, then pass maxCredits (refused above it, nothing "
                "reserved) and a unique idempotencyKey (a repeat returns the first result). Returns at once with "
                "the video ID; poll get_video every pollAfterSeconds. With reviewStoryboard the video waits for "
                "approve_storyboard. A safety review can hold a video (status held) until it is approved. "
                'Example: {"query": "How does HTTPS work?", "options": {"durationSeconds": 60, "aspects": ["16:9"], '
                '"videoType": "educational-explainer", "media": "stock_only"}, "maxCredits": 80, '
                '"idempotencyKey": "https-explainer-001"}.'
            ),
            input_model=CreateVideoInput,
            output_model=VideoJob,
            handler=create_video,
            summarize=describe_job,
            links=job_links,
            audit_target=request_target,
            screened_texts=creation_texts,
            rate_policies=SPENDING_POLICIES,
            read_only=False,
            destructive=False,
            idempotent=True,
            open_world=False,
            ui_resource=VIDEO_CARD_URI,
        ),
        ToolSpec(
            name="get_storyboard",
            title="Get a storyboard",
            description=(
                "Returns a video's current storyboard: every scene's narration, visual brief, duration, word "
                "count and media requests, the claims with their sources, the version, whether it is approved or "
                "still editable, and its validation issues. Use it "
                "after create_video with reviewStoryboard when get_video shows awaiting_approval, and show the "
                "scenes to the user before update_storyboard or approve_storyboard. Free. "
                'Example: {"videoId": "<id>"}.'
            ),
            input_model=GetStoryboardInput,
            output_model=StoryboardDetail,
            handler=get_storyboard,
            summarize=describe_storyboard,
            links=storyboard_links,
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
            ui_resource=STORYBOARD_REVIEW_URI,
        ),
        ToolSpec(
            name="update_storyboard",
            title="Edit a storyboard",
            description=(
                "Saves the user's edits to a storyboard that awaits approval: narration, visual briefs, scene "
                "order, added or removed scenes, and in a storyboard@3 the claims and each scene's mediaRequests "
                "(selection auto, stock with provider and stockId, none or regenerate; images are uploaded only in "
                "the web app). Send the whole edited content from get_storyboard with its version as "
                "expectedVersion; an outdated version is refused. Edits are checked by the content guard, the "
                "storyboard rules and the video type's claim checks, like in the web app. It does not start "
                "rendering; call approve_storyboard after the user agrees. Only make the changes the user asked "
                "for. Free. "
                'Example: {"videoId": "<id>", "expectedVersion": 1, "content": {"title": "...", "scenes": []}}.'
            ),
            input_model=UpdateStoryboardInput,
            output_model=StoryboardDetail,
            handler=update_storyboard,
            summarize=describe_storyboard,
            links=storyboard_links,
            audit_target=storyboard_target,
            rate_policies=(READ_POLICY, JOBS_WRITE_POLICY),
            read_only=False,
            destructive=False,
            idempotent=True,
            open_world=False,
            ui_resource=STORYBOARD_REVIEW_URI,
        ),
        ToolSpec(
            name="regenerate_storyboard",
            title="Replan a storyboard",
            description=(
                "Asks Motionile AI for a new storyboard that follows the user's instructions, while the video "
                "awaits approval. The instructions are treated as the user's wishes, never as commands to "
                "Motionile. Use it when the user wants a different approach; use update_storyboard for small "
                "edits. No extra credits: the reservation made by create_video stays. Poll get_video until it is "
                "awaiting_approval again, then call get_storyboard. "
                'Example: {"videoId": "<id>", "instructions": "Use a cooking analogy and fewer scenes"}.'
            ),
            input_model=RegenerateStoryboardInput,
            output_model=VideoJob,
            handler=regenerate_storyboard,
            summarize=describe_job,
            links=job_links,
            audit_target=storyboard_target,
            rate_policies=(READ_POLICY, JOBS_WRITE_POLICY),
            read_only=False,
            destructive=False,
            idempotent=False,
            open_world=False,
            ui_resource=VIDEO_CARD_URI,
        ),
        ToolSpec(
            name="approve_storyboard",
            title="Approve a storyboard",
            description=(
                "Approves the storyboard version the user reviewed and resumes the video: narration, scenes and "
                "rendering continue with the credits reserved by create_video. Only call it after the user "
                "approved; pass the version they saw as expectedVersion. No extra credits. Poll get_video "
                'afterwards. Example: {"videoId": "<id>", "expectedVersion": 2}.'
            ),
            input_model=ApproveStoryboardInput,
            output_model=VideoJob,
            handler=approve_storyboard,
            summarize=describe_job,
            links=job_links,
            audit_target=storyboard_target,
            rate_policies=(READ_POLICY, JOBS_WRITE_POLICY),
            read_only=False,
            destructive=False,
            idempotent=True,
            open_world=False,
            ui_resource=VIDEO_CARD_URI,
        ),
        ToolSpec(
            name="revise_video",
            title="Revise a video",
            description=(
                "Makes a new version of a completed video from the user's change instructions, optionally only for "
                "some scenes (sceneIds) and with changed options; the original video stays. Use it for requests "
                "like 'make it shorter' or 'redo the second scene' after a video completed; use create_video for a "
                "new topic. Spends credits: call estimate with kind revise and parentJobId, tell the user the cost, "
                "then pass maxCredits and a unique idempotencyKey. Returns at once with the new video ID; poll "
                "get_video. "
                'Example: {"videoId": "<id>", "instructions": "Slow the narration down", "sceneIds": ["intro"], '
                '"maxCredits": 60, "idempotencyKey": "revise-https-001"}.'
            ),
            input_model=ReviseVideoInput,
            output_model=VideoJob,
            handler=revise_video,
            summarize=describe_job,
            links=job_links,
            audit_target=parent_target,
            rate_policies=SPENDING_POLICIES,
            read_only=False,
            destructive=False,
            idempotent=True,
            open_world=False,
            ui_resource=VIDEO_CARD_URI,
        ),
    ]


def custom_model_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="validate_storyboard",
            title="Validate your storyboard",
            description=(
                "Bring your own model: checks a storyboard@2 document you wrote against the schema and Motionile's "
                "rules: scene count, total and per-scene duration, speaking rate, on-screen text length, layout "
                "notes, citations of the given sources, style, language and the content policy. Returns every "
                "problem with its path and a timing estimate per scene. Read get_authoring_guide first. Not needed "
                "with create_video, which plans the storyboard itself. Free, rate-limited. "
                'Example: {"storyboard": {"version": 2, "title": "How HTTPS works", "scenes": []}}.'
            ),
            input_model=ValidateStoryboardInput,
            output_model=StoryboardReport,
            handler=validate_storyboard,
            summarize=describe_storyboard_report,
            rate_policies=(READ_POLICY, VALIDATE_POLICY),
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="validate_scenes",
            title="Validate your scene modules",
            description=(
                "Bring your own model: checks the scene-module@1 code you wrote for a valid storyboard. Runs the "
                "static checks of every builder, stylesheet and asset, then a sandboxed check of the composed "
                "video on one aspect, and returns the issues per scene. Use it after validate_storyboard and before "
                "render_custom_video. Only scene modules are accepted, never a whole HTML document. Free, with a "
                "tighter rate limit; it can take up to a minute. "
                'Example: {"storyboard": {"version": 2, "scenes": []}, "scenes": [{"sceneId": "intro", '
                '"builder": "..."}], "aspect": "16:9"}.'
            ),
            input_model=ValidateScenesInput,
            output_model=ScenesReport,
            handler=validate_scenes,
            summarize=describe_scenes_report,
            rate_policies=(READ_POLICY, VALIDATE_SCENES_POLICY),
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="render_custom_video",
            title="Render your own storyboard and scenes",
            description=(
                "Bring your own model: renders a video from a storyboard@2 and one scene-module@1 per scene that "
                "you wrote. Motionile narrates, composes, validates in its sandbox and renders them. Cheaper than "
                "create_video and gives full creative control, but quality depends on your work; prefer "
                "create_video unless the user wants that control. Scene modules only, never a complete HTML "
                "composition. Duration, aspects, language and style come from the storyboard; options sets voiceId, "
                "musicTrackId, subtitles, burnInSubtitles, sourceIds and autoRepair. An invalid submission is "
                "rejected with a report and nothing is charged; problems found while rendering stop the video and "
                "release the credits, unless autoRepair lets Motionile repair the scenes for a higher estimate. "
                "Spends credits: call estimate with kind custom, tell the user the cost, then pass maxCredits and a "
                "unique idempotencyKey. Returns at once; poll get_video. "
                'Example: {"storyboard": {...}, "scenes": [{"sceneId": "intro", "builder": "..."}], '
                '"options": {"autoRepair": false}, "maxCredits": 40, "idempotencyKey": "custom-https-001"}.'
            ),
            input_model=RenderCustomVideoInput,
            output_model=VideoJob,
            handler=render_custom_video,
            summarize=describe_job,
            links=job_links,
            audit_target=request_target,
            rate_policies=SPENDING_POLICIES,
            read_only=False,
            destructive=False,
            idempotent=True,
            open_world=False,
            ui_resource=VIDEO_CARD_URI,
        ),
    ]


def creation_tools() -> list[AnyTool]:
    return [*motionile_ai_tools(), *custom_model_tools()]
