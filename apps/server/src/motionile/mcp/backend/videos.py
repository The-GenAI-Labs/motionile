from datetime import timedelta
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.engine.ai.job_options import JobStatus
from motionile.mcp.links import WebLinks, video_uri
from motionile.mcp.models.videos import (
    Rendition,
    ShareLink,
    UsedMemory,
    UsedSkill,
    UsedSource,
    VideoBrief,
    VideoCredits,
    VideoDetail,
    VideoError,
    VideoHold,
    VideoList,
    VideoMedia,
    VideoMediaItem,
    VideoRender,
    VideoState,
    VideoSummary,
    VideoValidation,
)
from motionile.mcp.principal import McpPrincipal
from motionile.modules.generation import (
    JobDetailView,
    JobFilter,
    JobNotFoundError,
    JobView,
    ShareCreateRequest,
    StoryboardNotFoundError,
    generation_service_for,
    share_service_for,
)
from motionile.modules.media import RenderNotFoundError, RenditionStatus, media_service_for, subtitles_key

TITLE_CHARS: Final = 120
POLL_SECONDS: Final = 10
APPROVAL_POLL_SECONDS: Final = 30
HELD_POLL_SECONDS: Final = 60
MILLISECONDS: Final = 1000.0


def title_of(view: JobView, storyboard_title: str | None = None) -> str:
    text = " ".join((storyboard_title or view.query).split())
    return text[:TITLE_CHARS] or "Untitled video"


def poll_after(view: JobView) -> int | None:
    if view.status.is_terminal:
        return None
    if view.status is JobStatus.HELD:
        return HELD_POLL_SECONDS
    return APPROVAL_POLL_SECONDS if view.status is JobStatus.AWAITING_APPROVAL else POLL_SECONDS


def hold_of(view: JobView) -> VideoHold | None:
    hold = view.hold
    if hold is None:
        return None
    return VideoHold(
        reason=hold.reason,
        held_at=hold.held_at.isoformat(),
        expires_at=hold.expires_at.isoformat() if hold.expires_at is not None else None,
    )


def media_of(view: JobDetailView) -> VideoMedia | None:
    summary = view.media_summary
    if summary is None:
        return None
    return VideoMedia(
        option=summary.option,
        generated_images_reserved=summary.generated_images_reserved,
        requested=summary.requested,
        ready=summary.ready,
        fallback=summary.fallback,
        generated=summary.generated,
        stock=summary.stock,
        uploaded=summary.uploaded,
        items=[
            VideoMediaItem(
                scene_id=item.scene_id,
                request_id=item.request_id,
                role=item.role,
                status=item.status,
                source=item.source,
                failure_code=item.failure_code,
            )
            for item in summary.items
        ],
    )


def validation_of(view: JobDetailView) -> VideoValidation | None:
    report = view.validation_report
    if report is None:
        return None
    return VideoValidation(
        valid=report.valid, errors=report.errors, warnings=report.warnings, issues=list(report.issues)
    )


class VideosAdapter:
    def __init__(self, resources: Resources, links: WebLinks) -> None:
        self._resources = resources
        self._links = links

    @property
    def _ttl(self) -> timedelta:
        return timedelta(seconds=self._resources.settings.media.signed_url_ttl_seconds)

    async def page(self, user_id: UUID, status: str | None, cursor: str | None, limit: int) -> VideoList:
        resources = self._resources
        codec = resources.cursor_codec
        async with resources.database.transaction() as session:
            service = generation_service_for(resources)
            page = await service.list_jobs(
                session,
                user_id,
                JobFilter(JobStatus(status) if status is not None else None),
                codec.decode(cursor) if cursor else None,
                limit,
            )
            titles = await service.storyboard_titles(session, user_id, [view.id for view in page.items])
        return VideoList(
            videos=[
                VideoSummary(
                    id=str(view.id),
                    title=title_of(view, titles.get(view.id)),
                    status=view.status.value,
                    stage=view.current_stage,
                    created_at=view.created_at.isoformat(),
                    completed_at=view.completed_at.isoformat() if view.completed_at else None,
                    credits_charged=view.credits_charged,
                    web_url=self._links.video(view.id),
                    resource_uri=video_uri(view.id),
                )
                for view in page.items
            ],
            next_cursor=codec.encode(page.next_cursor) if page.next_cursor is not None else None,
        )

    async def get(self, user_id: UUID, video_id: UUID) -> VideoDetail:
        resources = self._resources
        async with resources.database.transaction() as session:
            service = generation_service_for(resources)
            view = await service.get(session, user_id, video_id)
            title = await self._storyboard_title(session, user_id, video_id)
            renditions, subtitles = await self._media(session, user_id, view)
            share = await share_service_for(resources).current(session, user_id, video_id)
            render = await self._render(session, user_id, view)
        detail = self._detail(view, title, renditions, subtitles, share.url if share is not None else None)
        return detail.model_copy(update={"render": render})

    async def _render(self, session: AsyncSession, user_id: UUID, view: JobDetailView) -> VideoRender | None:
        if view.render_id is None or view.status.is_terminal:
            return None
        try:
            render = await media_service_for(self._resources).get_render(session, user_id, view.render_id)
        except RenderNotFoundError:
            return None
        return VideoRender(
            status=render.status.value,
            stage=render.stage.value if render.stage is not None else None,
            progress=render.progress,
        )

    async def _storyboard_title(self, session: AsyncSession, user_id: UUID, video_id: UUID) -> str | None:
        try:
            storyboard = await generation_service_for(self._resources).storyboard(session, user_id, video_id)
        except StoryboardNotFoundError:
            return None
        return storyboard.content.title

    async def _media(
        self, session: AsyncSession, user_id: UUID, view: JobDetailView
    ) -> tuple[list[Rendition], str | None]:
        if view.render_id is None or view.status is not JobStatus.COMPLETED:
            return [], None
        media = media_service_for(self._resources)
        listed = await media.renditions_for(session, user_id, view.render_id)
        renditions: list[Rendition] = []
        for item in listed:
            if item.status is not RenditionStatus.READY:
                continue
            signed = await media.signed_rendition(session, user_id, view.render_id, item.id, self._ttl)
            if signed is None:
                continue
            renditions.append(
                Rendition(
                    id=str(signed.rendition_id),
                    aspect=signed.aspect.value,
                    width=signed.width,
                    height=signed.height,
                    duration_seconds=signed.duration_ms / MILLISECONDS if signed.duration_ms is not None else None,
                    url=signed.url,
                    poster_url=signed.poster_url,
                    expires_in_seconds=int(signed.expires_in.total_seconds()),
                )
            )
        has_subtitles = any(item.subtitles_url is not None for item in listed)
        subtitles = (
            await media.signed_url(subtitles_key(user_id, view.render_id, "vtt"), self._ttl, owner_user_id=user_id)
            if has_subtitles
            else None
        )
        return renditions, subtitles

    def _detail(
        self,
        view: JobDetailView,
        title: str | None,
        renditions: list[Rendition],
        subtitles: str | None,
        share: str | None,
    ) -> VideoDetail:
        error = (
            VideoError(code=view.error_code, title=view.error_title, message=view.error_message)
            if view.error_code is not None
            else None
        )
        return VideoDetail(
            id=str(view.id),
            title=title_of(view, title),
            status=view.status.value,
            stage=view.current_stage,
            terminal=view.status.is_terminal,
            error=error,
            fallback_scene_ids=list(view.fallback_scene_ids),
            renditions=renditions,
            subtitles_url=subtitles,
            share_url=share,
            web_url=self._links.video(view.id),
            resource_uri=video_uri(view.id),
            parent_video_id=str(view.parent_job_id) if view.parent_job_id is not None else None,
            credits=VideoCredits(
                estimated=view.credits_estimated, reserved=view.credits_reserved, charged=view.credits_charged
            ),
            used_memories=[UsedMemory(id=str(item.id), kind=item.kind) for item in view.used_memories],
            used_sources=[UsedSource(title=item.title, uri=item.uri) for item in view.used_sources],
            used_skills=[UsedSkill(name=item.name, slug=item.slug, version=item.version) for item in view.used_skills],
            poll_after_seconds=poll_after(view),
            video_type=view.video_type,
            brand_profile_id=str(view.brand_profile_id) if view.brand_profile_id is not None else None,
            ai_disclosure=view.ai_disclosure.value if view.ai_disclosure is not None else None,
            hold=hold_of(view),
            media=media_of(view),
            claims=len(view.claims),
            claim_details=list(view.claims),
            validation=validation_of(view),
        )

    async def brief(self, user_id: UUID, video_id: UUID) -> VideoBrief:
        resources = self._resources
        async with resources.database.transaction() as session:
            view = await generation_service_for(resources).get(session, user_id, video_id)
        return VideoBrief(
            id=str(view.id), title=title_of(view), status=view.status.value, created_at=view.created_at.isoformat()
        )

    async def cancel(self, principal: McpPrincipal, video_id: UUID) -> VideoState:
        resources = self._resources
        async with resources.database.transaction() as session:
            view = await generation_service_for(resources).cancel(session, principal.user_id, video_id)
        return VideoState(
            id=str(view.id),
            status=view.status.value,
            stage=view.current_stage,
            cancel_requested=view.cancel_requested_at is not None,
            web_url=self._links.video(view.id),
        )

    async def delete(self, principal: McpPrincipal, video_id: UUID) -> None:
        resources = self._resources
        async with resources.database.transaction() as session:
            await generation_service_for(resources).delete(session, principal.user_id, video_id)

    async def share(self, user_id: UUID, video_id: UUID, aspect: str | None, allow_indexing: bool) -> ShareLink:
        resources = self._resources
        service = share_service_for(resources)
        async with resources.database.transaction() as session:
            if aspect is None:
                view = await service.ensure_link(session, user_id, video_id, allow_indexing=allow_indexing)
            else:
                request = ShareCreateRequest.model_validate({"aspect": aspect, "allowIndexing": allow_indexing})
                view = await service.create(session, user_id, video_id, request)
        return ShareLink(
            video_id=str(video_id),
            url=view.url,
            aspect=view.aspect,
            allow_indexing=view.allow_indexing,
            created_at=view.created_at.isoformat(),
        )

    async def revoke_share(self, user_id: UUID, video_id: UUID) -> int:
        resources = self._resources
        async with resources.database.transaction() as session:
            return await share_service_for(resources).revoke(session, user_id, video_id)

    async def video_of_render(self, render_id: UUID) -> UUID | None:
        resources = self._resources
        async with resources.database.transaction() as session:
            found = await generation_service_for(resources).video_of_render(session, render_id)
        return found[0] if found is not None else None

    async def owns(self, user_id: UUID, video_id: UUID) -> bool:
        try:
            await self.brief(user_id, video_id)
        except JobNotFoundError:
            return False
        return True
