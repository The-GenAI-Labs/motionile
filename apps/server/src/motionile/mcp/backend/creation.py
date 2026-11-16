from typing import Final, Literal
from uuid import UUID

from motionile.core.resources import Resources
from motionile.engine.ai.job_options import JobStatus
from motionile.engine.ai.storyboard_v3 import StoryboardV3
from motionile.mcp.backend.videos import poll_after, title_of
from motionile.mcp.errors import FieldProblem, ToolFailed, ToolFailure
from motionile.mcp.links import WebLinks, video_uri
from motionile.mcp.models.creation import (
    ApproveStoryboardInput,
    CreateVideoInput,
    EditableStoryboard,
    RegenerateStoryboardInput,
    RenderCustomVideoInput,
    ReviseVideoInput,
    ScenesReport,
    SceneTiming,
    StoryboardDetail,
    StoryboardReport,
    StoryboardRules,
    UpdateStoryboardInput,
    ValidateScenesInput,
    ValidateStoryboardInput,
    VideoJob,
)
from motionile.mcp.ports import ReservationHook
from motionile.mcp.principal import McpPrincipal
from motionile.modules.generation import (
    ApproveRequest,
    CustomRenderRequest,
    GenerationService,
    JobCreateRequest,
    JobView,
    RegenerateRequest,
    ReviseRequest,
    SceneValidationReport,
    SceneValidationRequest,
    StoryboardUpdateRequest,
    StoryboardValidationReport,
    StoryboardValidationRequest,
    StoryboardView,
    SubmissionInvalidError,
    generation_service_for,
)

MCP_KEY_PREFIX: Final = "mcp:"
MILLISECONDS: Final = 1000.0

type JobKind = Literal["motionile_ai", "custom", "revision"]


def mcp_key(idempotency_key: str) -> str:
    return f"{MCP_KEY_PREFIX}{idempotency_key}"


def job_kind(view: JobView) -> JobKind:
    if view.options.custom_render is not None:
        return "custom"
    if view.parent_job_id is not None:
        return "revision"
    return "motionile_ai"


def next_step_for(view: JobView) -> str:
    poll = poll_after(view)
    if view.status.is_terminal:
        return f"The video is {view.status.value}. Call get_video for its renditions or its error."
    if view.status is JobStatus.HELD:
        return (
            "A safety review is checking this video's content. It continues on its own once approved, or fails "
            f"and releases its credits. Poll get_video every {poll} seconds; nothing needs to be done meanwhile."
        )
    if view.status is JobStatus.AWAITING_APPROVAL:
        return (
            "The storyboard is ready. Call get_storyboard, show it to the user, apply their edits with "
            "update_storyboard and call approve_storyboard when they are happy."
        )
    if view.options.review_storyboard and view.status in {JobStatus.QUEUED, JobStatus.PLANNING}:
        return (
            f"The storyboard is being planned. Poll get_video every {poll} seconds; when the status is "
            "awaiting_approval, call get_storyboard."
        )
    return f"Poll get_video every {poll} seconds until terminal is true, then share the player link."


def rejection(error: SubmissionInvalidError) -> ToolFailure:
    return ToolFailure(
        code="validation_failed",
        message=(
            "The submission was rejected, so nothing was reserved or charged. Fix the listed problems "
            "(validate_storyboard and validate_scenes check them for free), then call render_custom_video again."
        ),
        reason=error.code,
        field_errors=tuple(
            FieldProblem(field=problem.path, message=problem.message, code=problem.code) for problem in error.problems
        ),
        details={"problemCount": len(error.problems)},
    )


def storyboard_next_step(report: StoryboardValidationReport) -> str:
    if report.valid:
        return "The storyboard is valid. Write one scene module per scene and check them with validate_scenes."
    return "Fix every error at its path and call validate_storyboard again. Warnings do not block rendering."


def scenes_next_step(report: SceneValidationReport) -> str:
    if not report.valid:
        return "Fix the reported scenes and call validate_scenes again, or set autoRepair on render_custom_video."
    if not report.sandbox_checked:
        return (
            "The static checks passed but the sandbox did not run; render_custom_video validates again before "
            "charging anything."
        )
    return (
        "The scenes passed. Call estimate with kind custom, confirm the cost with the user, then render_custom_video."
    )


def scene_timings(content: EditableStoryboard) -> list[SceneTiming]:
    requests = (
        {scene.id: len(scene.media_requests) for scene in content.scenes} if isinstance(content, StoryboardV3) else {}
    )
    return [
        SceneTiming(
            scene_id=scene.id,
            position=scene.position,
            target_seconds=scene.target_duration_ms / MILLISECONDS,
            words=len(scene.narration.split()),
            media_requests=requests.get(scene.id, 0),
        )
        for scene in content.scenes
    ]


class CreationAdapter:
    def __init__(self, resources: Resources, links: WebLinks, service: GenerationService | None = None) -> None:
        self._resources = resources
        self._links = links
        self._fixed_service = service

    @property
    def _service(self) -> GenerationService:
        return self._fixed_service or generation_service_for(self._resources)

    def _job(self, view: JobView) -> VideoJob:
        return VideoJob(
            id=str(view.id),
            title=title_of(view),
            status=view.status.value,
            stage=view.current_stage,
            terminal=view.status.is_terminal,
            kind=job_kind(view),
            review_storyboard=view.options.review_storyboard,
            estimated_credits=view.credits_estimated,
            reserved_credits=view.credits_reserved,
            parent_video_id=str(view.parent_job_id) if view.parent_job_id is not None else None,
            poll_after_seconds=poll_after(view),
            next_step=next_step_for(view),
            web_url=self._links.video(view.id),
            resource_uri=video_uri(view.id),
        )

    async def create(
        self, principal: McpPrincipal, request: CreateVideoInput, *, on_reserved: ReservationHook
    ) -> VideoJob:
        created = JobCreateRequest(topic_id=request.topic_id, query=request.query, options=request.options)
        async with self._resources.database.transaction() as session:
            view = await self._service.create(
                session,
                principal.user_id,
                created,
                mcp_key(request.idempotency_key),
                max_credits=request.max_credits,
                on_reserved=on_reserved,
            )
        return self._job(view)

    async def revise(
        self, principal: McpPrincipal, request: ReviseVideoInput, *, on_reserved: ReservationHook
    ) -> VideoJob:
        revision = ReviseRequest(
            instructions=request.instructions, scene_ids=list(request.scene_ids), options=request.options
        )
        view = await self._service.revise(
            self._resources.database.transaction,
            principal.user_id,
            request.video_id,
            revision,
            mcp_key(request.idempotency_key),
            max_credits=request.max_credits,
            on_reserved=on_reserved,
        )
        return self._job(view)

    async def render_custom(
        self, principal: McpPrincipal, request: RenderCustomVideoInput, *, on_reserved: ReservationHook
    ) -> VideoJob:
        submission = CustomRenderRequest(
            storyboard=request.storyboard, scenes=list(request.scenes), options=request.options
        )
        try:
            view = await self._service.create_custom_job(
                self._resources.database.transaction,
                principal.user_id,
                submission,
                idempotency_key=mcp_key(request.idempotency_key),
                max_credits=request.max_credits,
                on_reserved=on_reserved,
            )
        except SubmissionInvalidError as error:
            raise ToolFailed(rejection(error)) from None
        return self._job(view)

    async def storyboard(self, user_id: UUID, video_id: UUID) -> StoryboardDetail:
        async with self._resources.database.transaction() as session:
            view = await self._service.storyboard(session, user_id, video_id)
        return await self._detail(user_id, video_id, view)

    async def update_storyboard(self, user_id: UUID, request: UpdateStoryboardInput) -> StoryboardDetail:
        update = StoryboardUpdateRequest(expected_version=request.expected_version, content=request.content)
        view = await self._service.update_storyboard(
            self._resources.database.transaction, user_id, request.video_id, update
        )
        return await self._detail(user_id, request.video_id, view)

    async def regenerate_storyboard(self, user_id: UUID, request: RegenerateStoryboardInput) -> VideoJob:
        view = await self._service.regenerate(
            self._resources.database.transaction,
            user_id,
            request.video_id,
            RegenerateRequest(instructions=request.instructions),
        )
        return self._job(view)

    async def approve_storyboard(self, user_id: UUID, request: ApproveStoryboardInput) -> VideoJob:
        async with self._resources.database.transaction() as session:
            view = await self._service.approve(
                session, user_id, request.video_id, ApproveRequest(expected_version=request.expected_version)
            )
        return self._job(view)

    async def validate_storyboard(self, user_id: UUID, request: ValidateStoryboardInput) -> StoryboardReport:
        report = await self._service.validate_storyboard(
            self._resources.database.transaction,
            user_id,
            StoryboardValidationRequest(
                storyboard=request.storyboard,
                source_ids=list(request.source_ids),
                style_skill_id=request.style_skill_id,
            ),
        )
        return StoryboardReport(
            valid=report.valid,
            errors=report.errors,
            warnings=report.warnings,
            target_duration_seconds=report.target_duration_seconds,
            estimated_duration_seconds=report.estimated_duration_seconds,
            scenes=report.scenes,
            next_step=storyboard_next_step(report),
        )

    async def validate_scenes(self, user_id: UUID, request: ValidateScenesInput) -> ScenesReport:
        report = await self._service.validate_scenes(
            self._resources.database.transaction,
            user_id,
            SceneValidationRequest(
                storyboard=request.storyboard,
                scenes=list(request.scenes),
                aspect=request.aspect,
                style_skill_id=request.style_skill_id,
            ),
        )
        return ScenesReport(
            valid=report.valid,
            sandbox_checked=report.sandbox_checked,
            narration_timing=report.narration_timing,
            errors=report.errors,
            scenes=report.scenes,
            document_issues=report.document_issues,
            sandbox=report.sandbox,
            next_step=scenes_next_step(report),
        )

    async def _detail(self, user_id: UUID, video_id: UUID, view: StoryboardView) -> StoryboardDetail:
        async with self._resources.database.transaction() as session:
            job = await self._service.get(session, user_id, video_id)
        content = view.content
        limits = view.limits
        v3 = content if isinstance(content, StoryboardV3) else None
        return StoryboardDetail(
            video_id=str(video_id),
            video_status=job.status.value,
            version=view.version,
            approved=view.approved,
            editable=job.status is JobStatus.AWAITING_APPROVAL and not view.approved,
            origin=view.origin,
            valid=not view.issues,
            total_seconds=content.target_duration_ms / MILLISECONDS,
            scenes=scene_timings(content),
            issues=list(view.issues),
            limits=StoryboardRules(
                min_scenes=limits.min_scenes,
                max_scenes=limits.max_scenes,
                duration_tolerance_percent=limits.duration_tolerance_percent,
                min_words_per_second=limits.min_words_per_second,
                max_words_per_second=limits.max_words_per_second,
            ),
            video_type=v3.video_type if v3 is not None else None,
            claims=list(v3.claims) if v3 is not None else [],
            content=content,
            updated_at=view.updated_at.isoformat(),
            web_url=self._links.video(video_id),
            resource_uri=video_uri(video_id),
        )
