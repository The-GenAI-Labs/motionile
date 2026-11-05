from motionile.mcp.confirmations import Declined, confirm
from motionile.mcp.context import NeedsInput, ToolContext
from motionile.mcp.models.videos import (
    CancelVideoInput,
    CreateShareLinkInput,
    DeleteResult,
    DeleteVideoInput,
    GetVideoInput,
    ListVideosInput,
    RevokeResult,
    RevokeShareLinkInput,
    ShareLink,
    VideoDetail,
    VideoIdInput,
    VideoList,
    VideoState,
)
from motionile.mcp.registry import READ_POLICY, AnyTool, LinkSpec, ToolSpec
from motionile.mcp.ui.resources import VIDEO_CARD_URI

JOBS_WRITE_POLICY = "jobs.write"
SHARE_POLICY = "share.manage"


async def list_videos(ctx: ToolContext, args: ListVideosInput) -> VideoList:
    return await ctx.runtime.backends.videos.page(ctx.user_id, args.status, args.cursor, args.limit)


async def get_video(ctx: ToolContext, args: GetVideoInput) -> VideoDetail:
    return await ctx.runtime.backends.videos.get(ctx.user_id, args.video_id)


async def cancel_video(ctx: ToolContext, args: CancelVideoInput) -> VideoState:
    return await ctx.runtime.backends.videos.cancel(ctx.principal, args.video_id)


async def delete_video(ctx: ToolContext, args: DeleteVideoInput) -> DeleteResult | NeedsInput:
    brief = await ctx.runtime.backends.videos.brief(ctx.user_id, args.video_id)
    decision = await confirm(
        ctx,
        title="Delete a video",
        message=(
            f'Delete the video "{brief.title}" ({brief.status}, created {brief.created_at}) with its renditions, '
            "share links and storyboard. This cannot be undone."
        ),
    )
    if isinstance(decision, NeedsInput):
        return decision
    if isinstance(decision, Declined):
        outcome = "declined" if decision.action == "declined" else "cancelled"
        return DeleteResult(video_id=str(args.video_id), deleted=False, outcome=outcome)
    await ctx.runtime.backends.videos.delete(ctx.principal, args.video_id)
    return DeleteResult(video_id=str(args.video_id), deleted=True, outcome="done")


async def create_share_link(ctx: ToolContext, args: CreateShareLinkInput) -> ShareLink:
    return await ctx.runtime.backends.videos.share(ctx.user_id, args.video_id, args.aspect, args.allow_indexing)


async def revoke_share_link(ctx: ToolContext, args: RevokeShareLinkInput) -> RevokeResult:
    count = await ctx.runtime.backends.videos.revoke_share(ctx.user_id, args.video_id)
    return RevokeResult(video_id=str(args.video_id), revoked_links=count)


def video_target(args: VideoIdInput) -> tuple[str, str]:
    return ("job", str(args.video_id))


def video_links(out: VideoDetail) -> list[LinkSpec]:
    links = [LinkSpec(uri=out.web_url, name=out.title, description="Open in Motionile", mime_type="text/html")]
    links.extend(
        LinkSpec(
            uri=rendition.url,
            name=f"{out.title} ({rendition.aspect})",
            description=f"Playable MP4, valid for {rendition.expires_in_seconds} seconds",
            mime_type="video/mp4",
        )
        for rendition in out.renditions
    )
    if out.share_url is not None:
        links.append(LinkSpec(uri=out.share_url, name="Public share page", mime_type="text/html"))
    return links


def describe_video(out: VideoDetail) -> str:
    if out.status == "completed":
        return f'"{out.title}" is ready with {len(out.renditions)} renditions. Watch: {out.web_url}'
    if out.error is not None:
        return f'"{out.title}" {out.status}: {out.error.message or out.error.code}'
    stage = f" ({out.stage})" if out.stage else ""
    poll = f" Check again in {out.poll_after_seconds} seconds." if out.poll_after_seconds else ""
    return f'"{out.title}" is {out.status}{stage}.{poll}'


def videos_tools() -> list[AnyTool]:
    return [
        ToolSpec(
            name="list_videos",
            title="List videos",
            description=(
                "Lists the user's videos, newest first, with status and a link to each. Use it to find a video "
                "ID or to see what is still rendering. Use get_video for one video's details. Free. "
                'Example: {"status": "completed", "limit": 10}.'
            ),
            input_model=ListVideosInput,
            output_model=VideoList,
            handler=list_videos,
            summarize=lambda out: f"{len(out.videos)} videos.",
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="get_video",
            title="Get a video",
            description=(
                "Returns one video's status, stage, errors, fallback notices, playable renditions with short-lived "
                "links, subtitles, share link and what it used (memories, sources, skills). Poll it after "
                "create_video every pollAfterSeconds until terminal is true. Free. "
                'Example: {"videoId": "<id>"}.'
            ),
            input_model=GetVideoInput,
            output_model=VideoDetail,
            handler=get_video,
            summarize=describe_video,
            links=video_links,
            read_only=True,
            destructive=False,
            idempotent=True,
            open_world=False,
            ui_resource=VIDEO_CARD_URI,
        ),
        ToolSpec(
            name="cancel_video",
            title="Cancel a video",
            description=(
                "Stops a video that is still being made and releases its reserved credits. Only use it when the "
                "user asks to stop a video. A finished video cannot be cancelled; use delete_video. Free. "
                'Example: {"videoId": "<id>"}.'
            ),
            input_model=CancelVideoInput,
            output_model=VideoState,
            handler=cancel_video,
            summarize=lambda out: f"Video {out.id} is {out.status}.",
            audit_target=video_target,
            rate_policies=(READ_POLICY, JOBS_WRITE_POLICY),
            read_only=False,
            destructive=True,
            idempotent=True,
            open_world=False,
        ),
        ToolSpec(
            name="delete_video",
            title="Delete a video",
            description=(
                "Permanently deletes a finished, failed or cancelled video with its renditions and share links. "
                "Only use it when the user explicitly asks. The user confirms first, in the chat or through a "
                'Motionile link; nothing is deleted before that. Free. Example: {"videoId": "<id>"}.'
            ),
            input_model=DeleteVideoInput,
            output_model=DeleteResult,
            handler=delete_video,
            summarize=lambda out: "Video deleted." if out.deleted else f"Nothing was deleted ({out.outcome}).",
            audit_target=video_target,
            rate_policies=(READ_POLICY, JOBS_WRITE_POLICY),
            read_only=False,
            destructive=True,
            idempotent=True,
            open_world=False,
            confirmable=True,
        ),
        ToolSpec(
            name="create_share_link",
            title="Create a share link",
            description=(
                "Creates or returns the public share page of a finished video, optionally indexable by search "
                "engines. Anyone with the link can watch it, so only share when the user asks. Free. "
                'Example: {"videoId": "<id>", "aspect": "9:16"}.'
            ),
            input_model=CreateShareLinkInput,
            output_model=ShareLink,
            handler=create_share_link,
            summarize=lambda out: f"Share page: {out.url}",
            links=lambda out: [LinkSpec(uri=out.url, name="Public share page", mime_type="text/html")],
            audit_target=video_target,
            rate_policies=(READ_POLICY, SHARE_POLICY),
            read_only=False,
            destructive=False,
            idempotent=False,
            open_world=True,
        ),
        ToolSpec(
            name="revoke_share_link",
            title="Revoke share links",
            description=(
                "Turns off every public share link of a video so nobody can open it any more. Use it when the user "
                'wants a video private again. Free. Example: {"videoId": "<id>"}.'
            ),
            input_model=RevokeShareLinkInput,
            output_model=RevokeResult,
            handler=revoke_share_link,
            summarize=lambda out: f"{out.revoked_links} share links revoked.",
            audit_target=video_target,
            rate_policies=(READ_POLICY, SHARE_POLICY),
            read_only=False,
            destructive=True,
            idempotent=True,
            open_world=False,
        ),
    ]
