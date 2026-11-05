import re
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.alerts import raise_alert
from motionile.core.clock import Clock
from motionile.core.errors import AppError
from motionile.core.events import EventBus
from motionile.core.ids import new_id
from motionile.core.metrics import emit_after_commit, emit_job_outcome
from motionile.core.pagination import Cursor
from motionile.engine.ai.byom import SubmissionProblem, coverage_problems, estimated_narration, total_rate_warnings
from motionile.engine.ai.citations import preserve_citations
from motionile.engine.ai.guardrails import GuardResult
from motionile.engine.ai.job_options import (
    PREVIEW_DURATION_SECONDS,
    AspectName,
    CustomRender,
    JobOptions,
    JobStatus,
    RevisionRequest,
)
from motionile.engine.ai.llm.models import LlmErrorCode
from motionile.engine.ai.ports import JobSource
from motionile.engine.ai.scenes.composer import ComposeError, compose
from motionile.engine.ai.scenes.models import SceneModule
from motionile.engine.ai.scenes.style_tokens import style_tokens_for
from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.render.models import Aspect
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.audit import record as record_audit
from motionile.modules.credits import (
    CreditsService,
    InsufficientCreditsError,
    ReservationNotActiveError,
    ReservationNotFoundError,
    ReservationView,
    ReserveCommand,
)
from motionile.modules.generation.admission import JobAdmission
from motionile.modules.generation.byom_schemas import (
    AuthoringGuideView,
    CreateQuoteRequest,
    CustomChargingParametersView,
    CustomQuoteRequest,
    CustomRenderOptions,
    CustomRenderRequest,
    QuoteRequest,
    QuoteView,
    SceneValidationReport,
    SceneValidationRequest,
    StoryboardValidationReport,
    StoryboardValidationRequest,
)
from motionile.modules.generation.charging import ChargingParameters, charge_cap, charge_for, custom_charge_for
from motionile.modules.generation.check_gateway import CheckTimedOutError
from motionile.modules.generation.context_repository import JobContextStore, SqlJobContextRepository
from motionile.modules.generation.deletion import JobDeletionHooks, job_deletion_hooks
from motionile.modules.generation.edits import changed_texts, instructions_digest
from motionile.modules.generation.event_payloads import sanitize_payload
from motionile.modules.generation.events import JobCompleted
from motionile.modules.generation.exceptions import (
    AiUnavailableError,
    InputRefusedError,
    JobInsufficientCreditsError,
    JobNotCancellableError,
    JobNotDeletableError,
    JobNotFoundError,
    JobNotRevisableError,
    JobOptionsInvalidError,
    MaxCreditsExceededError,
    StoryboardInvalidError,
    StoryboardNotEditableError,
    StoryboardNotFoundError,
    StoryboardVersionConflictError,
    SubmissionInvalidError,
    TooManyActiveJobsError,
    TopicNotFoundError,
)
from motionile.modules.generation.feedback_repository import FeedbackStore, SqlFeedbackRepository
from motionile.modules.generation.models import Job
from motionile.modules.generation.models import Storyboard as StoryboardRow
from motionile.modules.generation.options import (
    OptionInputs,
    OptionResolver,
    auto_repair_of,
    build_options,
    custom_estimate_for,
    estimate_for,
    web_search_priced,
    with_revision,
)
from motionile.modules.generation.ports import (
    CheckpointPurger,
    CompositionCheckGateway,
    EditGuard,
    JobDispatch,
    RenderCleanup,
    ResumeKind,
    SubmissionGuard,
    TopicLookup,
)
from motionile.modules.generation.repository import (
    JobFilter,
    JobStore,
    NewJob,
    NewJobEvent,
    NewScene,
    NewStoryboard,
    SqlJobRepository,
    sources_for,
)
from motionile.modules.generation.runtime_settings import JOB_RESERVATION_TTL, RuntimeSettings
from motionile.modules.generation.schemas import (
    ApproveRequest,
    ChargingParametersView,
    EstimateRequest,
    EstimateView,
    JobCreateRequest,
    JobDetailView,
    JobOptionsRequest,
    JobView,
    RegenerateRequest,
    ReviseRequest,
    SkillTryRequest,
    StoryboardUpdateRequest,
    StoryboardView,
)
from motionile.modules.generation.settlement import JobSettlementHooks, ReservationHook, job_settlement_hooks
from motionile.modules.generation.submissions import (
    OPTIONS_PATH,
    SandboxResult,
    aspect_problems,
    custom_inputs,
    custom_key,
    guide_view,
    module_static_problems,
    preflight_scope,
    problem_for_compose,
    refusal_problems,
    scene_report,
    storyboard_checks,
    storyboard_report,
    style_problems,
    submission_problems,
    submission_texts,
)
from motionile.modules.generation.views import (
    JobContext,
    detail_view,
    feedback_view,
    issue_errors,
    job_source,
    job_view,
    scene_citations,
    storyboard_issues,
    storyboard_view,
    validation_view,
)
from motionile.modules.media import CompositionCheckRequest
from motionile.modules.memory import defer_propose_from_job

JOB_REF_TYPE = "job"
AUDIT_TARGET = "job"
ERROR_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
ERROR_MESSAGE_LIMIT = 2_000
CANCELLED_BY_USER = "cancelled_by_user"
RESERVATION_LOST_ALERT = "generation.reservation_lost"
IMMEDIATE_CANCEL_SOURCES = frozenset({JobStatus.QUEUED, JobStatus.AWAITING_APPROVAL})
USER_ORIGIN = "user"
INTAKE_STAGE = "intake"

type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[UUID]]
type StoreFactory = Callable[[AsyncSession], JobStore]
type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type ContextFactory = Callable[[AsyncSession], JobContextStore]
type FeedbackFactory = Callable[[AsyncSession], FeedbackStore]
type CompletionHook = Callable[[AsyncSession, UUID], None]


def create_key(client_key: str) -> str:
    return f"create:{client_key}"


def revise_key(parent_id: UUID, client_key: str) -> str:
    return f"revise:{parent_id}:{client_key}"


def try_key(skill_id: UUID, client_key: str) -> str:
    return f"try:{skill_id}:{client_key}"


def reserve_key(job_id: UUID) -> str:
    return f"job:{job_id}:reserve"


def commit_key(job_id: UUID) -> str:
    return f"job:{job_id}:commit"


def release_key(job_id: UUID) -> str:
    return f"job:{job_id}:release"


@dataclass(frozen=True, slots=True)
class JobsPage:
    items: list[JobView]
    next_cursor: Cursor | None


@dataclass(frozen=True, slots=True)
class GenerationDeps:
    credits: CreditsService
    settings: RuntimeSettings
    options: OptionResolver
    topics: TopicLookup
    edit_guard: EditGuard
    renders: RenderCleanup
    checkpoints: CheckpointPurger
    clock: Clock
    events: EventBus
    dispatch: JobDispatch
    store_factory: StoreFactory = SqlJobRepository
    audit: AuditRecorder = record_audit
    context_factory: ContextFactory = SqlJobContextRepository
    feedback_factory: FeedbackFactory = SqlFeedbackRepository
    on_completed: CompletionHook = defer_propose_from_job
    deletion: JobDeletionHooks = job_deletion_hooks
    settlement: JobSettlementHooks = job_settlement_hooks
    submission_guard: SubmissionGuard | None = None
    preflight: CompositionCheckGateway | None = None
    admission: JobAdmission | None = None


@dataclass(frozen=True, slots=True)
class EditPreview:
    unchanged: StoryboardView | None
    texts: list[str]


@dataclass(frozen=True, slots=True)
class SpendControl:
    max_credits: int | None = None
    on_reserved: ReservationHook | None = None


@dataclass(frozen=True, slots=True)
class Submission:
    storyboard: Storyboard
    modules: tuple[SceneModule, ...]


@dataclass(frozen=True, slots=True)
class JobDraft:
    user_id: UUID
    source: JobSource
    topic_id: UUID | None
    parent_job_id: UUID | None
    query: str
    options: JobOptions
    idempotency_key: str
    submission: Submission | None = None


def require_allowed(result: GuardResult) -> None:
    if not result.allowed and result.code is not None:
        raise InputRefusedError(result.code)


def charging_view(parameters: ChargingParameters) -> ChargingParametersView:
    return ChargingParametersView(
        base_credits=parameters.base_credits,
        credits_per_second=parameters.credits_per_second,
        extra_aspect_percent=parameters.extra_aspect_percent,
        cloned_voice_premium=parameters.cloned_voice_premium,
        web_search_credits=parameters.web_search_credits,
        preview_credits=parameters.preview_credits,
    )


def revision_base(parent: Job) -> JobOptions:
    return JobOptions.model_validate(parent.options).model_copy(
        update={"revision": None, "preview": False, "custom_render": None}
    )


class GenerationService:
    def __init__(self, deps: GenerationDeps) -> None:
        self._deps = deps

    def _store(self, session: AsyncSession) -> JobStore:
        return self._deps.store_factory(session)

    async def estimate(self, session: AsyncSession, user_id: UUID, request: EstimateRequest) -> EstimateView:
        options = await self._deps.options.resolve(session, user_id, OptionInputs.from_request(request.options))
        parameters = await self._deps.settings.charging(session)
        amount = estimate_for(parameters, options)
        wallet = await self._deps.credits.wallet(session, user_id)
        return EstimateView(
            credits=amount,
            available_credits=wallet.available,
            affordable=wallet.available >= amount,
            seconds=options.duration_seconds,
            aspect_count=len(options.aspects),
            cloned_voice=options.voice_is_cloned,
            web_search=options.web_search or "off",
            web_search_credits=parameters.web_search_credits if web_search_priced(options) else 0,
            preview=options.preview,
            preview_credits=parameters.preview_credits if options.preview else 0,
            parameters=charging_view(parameters),
        )

    async def quote(self, session: AsyncSession, user_id: UUID, request: QuoteRequest) -> QuoteView:
        options = await self._quoted_options(session, user_id, request)
        parameters = await self._deps.settings.charging(session)
        wallet = await self._deps.credits.wallet(session, user_id)
        custom_parameters: CustomChargingParametersView | None = None
        repair_credits = 0
        if options.custom_render is None:
            amount = estimate_for(parameters, options)
        else:
            custom = await self._deps.settings.custom_charging(session)
            amount = custom_estimate_for(parameters, custom, options, auto_repair=auto_repair_of(options))
            repair_credits = amount - custom_estimate_for(parameters, custom, options, auto_repair=False)
            custom_parameters = CustomChargingParametersView(
                base_credits=custom.base_credits,
                credits_per_second=custom.credits_per_second,
                repair_percent=custom.repair_percent,
                extra_aspect_percent=parameters.extra_aspect_percent,
                cloned_voice_premium=parameters.cloned_voice_premium,
            )
        return QuoteView(
            kind=request.kind,
            formula="standard" if options.custom_render is None else "custom",
            credits=amount,
            available_credits=wallet.available,
            affordable=wallet.available >= amount,
            seconds=options.duration_seconds,
            aspect_count=len(options.aspects),
            cloned_voice=options.voice_is_cloned,
            web_search=options.web_search or "off",
            web_search_credits=parameters.web_search_credits if web_search_priced(options) else 0,
            auto_repair=auto_repair_of(options),
            repair_credits=repair_credits,
            parameters=charging_view(parameters),
            custom_parameters=custom_parameters,
        )

    async def _quoted_options(self, session: AsyncSession, user_id: UUID, request: QuoteRequest) -> JobOptions:
        resolver = self._deps.options
        if isinstance(request, CreateQuoteRequest):
            return await resolver.resolve(session, user_id, OptionInputs.from_request(request.options))
        if isinstance(request, CustomQuoteRequest):
            quoted = request.options
            inputs = OptionInputs(
                duration_seconds=quoted.duration_seconds,
                aspects=list(quoted.aspects),
                voice_id=quoted.voice_id,
                review_storyboard=False,
                web_search="off",
                pinned_skill_ids=[],
                show_sources_card=False,
            )
            options = await resolver.resolve(session, user_id, inputs)
            return build_options({"custom_render": CustomRender(auto_repair=quoted.auto_repair)}, options)
        parent = await self._owned(self._store(session), user_id, request.parent_job_id)
        if parent.status != JobStatus.COMPLETED.value:
            raise JobNotRevisableError
        overrides = OptionInputs.from_overrides(request.options)
        return await resolver.resolve(session, user_id, overrides, revision_base(parent))

    async def create(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_id: UUID,
        request: JobCreateRequest,
        idempotency_key: str,
        context: AuditContext | None = None,
        *,
        max_credits: int | None = None,
        on_reserved: ReservationHook | None = None,
    ) -> JobView:
        return await self._create_scoped(
            session,
            user_id,
            request,
            create_key(idempotency_key),
            context,
            spend=SpendControl(max_credits, on_reserved),
        )

    async def try_skill(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        user_id: UUID,
        skill_id: UUID,
        request: SkillTryRequest,
        idempotency_key: str,
        context: AuditContext | None = None,
    ) -> JobView:
        created = JobCreateRequest(
            topic_id=request.topic_id,
            query=request.query,
            options=JobOptionsRequest(
                duration_seconds=PREVIEW_DURATION_SECONDS,
                voice_id=request.voice_id,
                pinned_skill_ids=[skill_id],
                web_search="off",
            ),
        )
        return await self._create_scoped(
            session, user_id, created, try_key(skill_id, idempotency_key), context, preview=True
        )

    async def _create_scoped(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_id: UUID,
        request: JobCreateRequest,
        scoped_key: str,
        context: AuditContext | None,
        *,
        preview: bool = False,
        spend: SpendControl | None = None,
    ) -> JobView:
        store = self._store(session)
        replayed = await store.get_by_key(user_id, scoped_key)
        if replayed is not None:
            return await self._view(store, replayed)
        source, topic_id, query = await self._source(session, request)
        options = await self._deps.options.resolve(
            session, user_id, OptionInputs.from_request(request.options, preview=preview)
        )
        draft = JobDraft(user_id, source, topic_id, None, query, options, scoped_key)
        return await self._admit(session, store, draft, context, spend or SpendControl())

    async def revise(  # noqa: PLR0913, PLR0917
        self,
        transaction: Transaction,
        user_id: UUID,
        parent_id: UUID,
        request: ReviseRequest,
        idempotency_key: str,
        context: AuditContext | None = None,
        *,
        max_credits: int | None = None,
        on_reserved: ReservationHook | None = None,
    ) -> JobView:
        scoped_key = revise_key(parent_id, idempotency_key)
        async with transaction() as session:
            store = self._store(session)
            replayed = await store.get_by_key(user_id, scoped_key)
            if replayed is not None:
                return await self._view(store, replayed)
            await self._revisable_parent(store, user_id, parent_id, request)
        require_allowed(await self._deps.edit_guard.check_instructions(user_id, parent_id, request.instructions))
        async with transaction() as session:
            store = self._store(session)
            parent = await self._revisable_parent(store, user_id, parent_id, request)
            options = await self._deps.options.resolve(
                session, user_id, OptionInputs.from_overrides(request.options), revision_base(parent)
            )
            revised = with_revision(
                options, RevisionRequest(instructions=request.instructions, scene_ids=request.scene_ids)
            )
            draft = JobDraft(
                user_id=user_id,
                source=job_source(parent.source),
                topic_id=parent.topic_id,
                parent_job_id=parent.id,
                query=parent.query,
                options=revised,
                idempotency_key=scoped_key,
            )
            return await self._admit(session, store, draft, context, SpendControl(max_credits, on_reserved))

    async def validate_storyboard(
        self, transaction: Transaction, user_id: UUID, request: StoryboardValidationRequest
    ) -> StoryboardValidationReport:
        storyboard = request.storyboard
        inputs = custom_inputs(storyboard, CustomRenderOptions(source_ids=request.source_ids))
        async with transaction() as session:
            limits = await self._deps.settings.storyboard_limits(session)
            errors = await self._option_problems(session, user_id, inputs)
            allowed = await self._deps.context_factory(session).source_chunk_ids(
                user_id, request.source_ids, storyboard.cited_chunk_ids
            )
        errors.extend(storyboard_checks(storyboard, limits, allowed))
        guard = self._submission_guard()
        errors.extend(refusal_problems(await guard.check_submission(user_id, submission_texts(storyboard, ()))))
        return storyboard_report(storyboard, limits, errors, total_rate_warnings(storyboard, limits))

    async def validate_scenes(
        self, transaction: Transaction, user_id: UUID, request: SceneValidationRequest
    ) -> SceneValidationReport:
        storyboard, modules = request.storyboard, list(request.scenes)
        aspect = request.aspect or storyboard.aspects[0]
        async with transaction() as session:
            limits = await self._deps.settings.storyboard_limits(session)
        problems = [
            *coverage_problems(storyboard, modules),
            *aspect_problems(storyboard, aspect),
            *style_problems(storyboard),
        ]
        tokens = style_tokens_for(storyboard.style_skill)
        if problems or tokens is None or module_static_problems(modules):
            return scene_report(storyboard, modules, aspect, problems, SandboxResult("not_run"))
        try:
            html = compose(modules, storyboard, tokens)
        except ComposeError as error:
            problems.append(problem_for_compose(str(error)))
            return scene_report(storyboard, modules, aspect, problems, SandboxResult("not_run"))
        sandbox = await self._sandbox(user_id, html, aspect, estimated_narration(storyboard, limits))
        return scene_report(storyboard, modules, aspect, problems, sandbox)

    async def create_custom_job(  # noqa: PLR0913
        self,
        transaction: Transaction,
        user_id: UUID,
        request: CustomRenderRequest,
        *,
        idempotency_key: str,
        max_credits: int,
        on_reserved: ReservationHook | None = None,
        context: AuditContext | None = None,
    ) -> JobView:
        scoped_key = custom_key(idempotency_key)
        storyboard, modules = request.storyboard, tuple(request.scenes)
        auto_repair = request.options.auto_repair
        async with transaction() as session:
            store = self._store(session)
            replayed = await store.get_by_key(user_id, scoped_key)
            if replayed is not None:
                return await self._view(store, replayed)
            resolved = await self._deps.options.resolve(session, user_id, custom_inputs(storyboard, request.options))
            options = build_options({"custom_render": CustomRender(auto_repair=auto_repair)}, resolved)
            limits = await self._deps.settings.storyboard_limits(session)
            allowed = await self._deps.context_factory(session).source_chunk_ids(
                user_id, options.source_ids, storyboard.cited_chunk_ids
            )
        problems = submission_problems(storyboard, modules, limits, allowed, auto_repair=auto_repair)
        if problems:
            raise SubmissionInvalidError(problems)
        guard = self._submission_guard()
        require_allowed(await guard.check_submission(user_id, submission_texts(storyboard, modules)))
        draft = JobDraft(
            user_id=user_id,
            source="mcp",
            topic_id=None,
            parent_job_id=None,
            query=storyboard.title,
            options=options,
            idempotency_key=scoped_key,
            submission=Submission(storyboard, modules),
        )
        async with transaction() as session:
            spend = SpendControl(max_credits, on_reserved)
            return await self._admit(session, self._store(session), draft, context, spend)

    @staticmethod
    def authoring_guide() -> AuthoringGuideView:
        return guide_view()

    async def _option_problems(
        self, session: AsyncSession, user_id: UUID, inputs: OptionInputs
    ) -> list[SubmissionProblem]:
        try:
            await self._deps.options.resolve(session, user_id, inputs)
        except AppError as error:
            return [SubmissionProblem(path=OPTIONS_PATH, code=error.code, message=error.detail or error.title)]
        return []

    def _submission_guard(self) -> SubmissionGuard:
        guard = self._deps.submission_guard
        if guard is None:
            raise AiUnavailableError(LlmErrorCode.LLM_UNAVAILABLE)
        return guard

    async def _sandbox(
        self, user_id: UUID, html: str, aspect: AspectName, narration: NarrationDocument
    ) -> SandboxResult:
        gateway = self._deps.preflight
        if gateway is None:
            return SandboxResult("unavailable")
        request = CompositionCheckRequest(html=html, narration=narration, aspects=(Aspect(aspect),))
        try:
            outcome = await gateway.run(preflight_scope(user_id), request)
        except CheckTimedOutError:
            return SandboxResult("timed_out")
        return SandboxResult("passed" if outcome.report.valid else "failed", outcome.report)

    async def get(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> JobDetailView:
        store = self._store(session)
        job = await self._owned(store, user_id, job_id)
        view = await self._view(store, job)
        return detail_view(view, await self._job_context(session, store, user_id, job))

    async def _job_context(self, session: AsyncSession, store: JobStore, user_id: UUID, job: Job) -> JobContext:
        context = self._deps.context_factory(session)
        row = await store.latest_storyboard(user_id, job.id)
        storyboard = Storyboard.model_validate(row.content) if row is not None else None
        resolved = await context.citations(user_id, storyboard.cited_chunk_ids if storyboard is not None else [])
        feedback = await self._deps.feedback_factory(session).get(user_id, job.id)
        return JobContext(
            memories=await context.used_memories(user_id, job.id),
            sources=await context.used_sources(user_id, job.id),
            skills=await context.used_skills(user_id, job.id),
            citations=scene_citations(storyboard, resolved),
            searched=await context.web_searched(job.id),
            feedback=feedback_view(feedback) if feedback is not None else None,
            validation=validation_view(job),
        )

    async def list_jobs(
        self, session: AsyncSession, user_id: UUID, job_filter: JobFilter, cursor: Cursor | None, limit: int
    ) -> JobsPage:
        store = self._store(session)
        rows = await store.page(user_id, job_filter, cursor, limit)
        shown = rows[:limit]
        next_cursor = Cursor(shown[-1].created_at, shown[-1].id) if len(rows) > limit and shown else None
        completed = [job.id for job in shown if job.status == JobStatus.COMPLETED.value]
        fallbacks = await store.fallback_scene_keys(completed)
        return JobsPage([job_view(job, fallbacks.get(job.id, ())) for job in shown], next_cursor)

    async def storyboard(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> StoryboardView:
        store = self._store(session)
        job = await self._owned(store, user_id, job_id)
        row = await store.latest_storyboard(user_id, job_id)
        if row is None:
            raise StoryboardNotFoundError
        limits = await self._deps.settings.storyboard_limits(session)
        return storyboard_view(row, JobOptions.model_validate(job.options), limits)

    async def update_storyboard(
        self, transaction: Transaction, user_id: UUID, job_id: UUID, request: StoryboardUpdateRequest
    ) -> StoryboardView:
        async with transaction() as session:
            preview = await self._preview_edit(session, user_id, job_id, request)
        if preview.unchanged is not None:
            return preview.unchanged
        if preview.texts:
            require_allowed(await self._deps.edit_guard.check_edit(user_id, job_id, preview.texts))
        async with transaction() as session:
            return await self._save_edit(session, user_id, job_id, request)

    async def regenerate(
        self, transaction: Transaction, user_id: UUID, job_id: UUID, request: RegenerateRequest
    ) -> JobView:
        async with transaction() as session:
            self._require_awaiting_approval(await self._owned(self._store(session), user_id, job_id))
        require_allowed(await self._deps.edit_guard.check_instructions(user_id, job_id, request.instructions))
        async with transaction() as session:
            return await self._request_regeneration(session, user_id, job_id, request)

    async def approve(
        self,
        session: AsyncSession,
        user_id: UUID,
        job_id: UUID,
        request: ApproveRequest,
        context: AuditContext | None = None,
    ) -> JobView:
        store = self._store(session)
        job = await self._locked(store, user_id, job_id)
        latest = await self._editable_storyboard(store, user_id, job, request.expected_version)
        if not await store.approve_storyboard(latest.id, user_id, self._deps.clock.now()):
            raise StoryboardNotEditableError
        await store.add_event(
            NewJobEvent(job_id, "approval.granted", stage="approval", payload={"version": latest.version})
        )
        await self._audit(session, user_id, "job.approved", job_id, {"version": latest.version}, context)
        self._deps.dispatch.resume(session, job_id, ResumeKind.APPROVE, None)
        return await self._view(store, job)

    async def cancel(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, context: AuditContext | None = None
    ) -> JobView:
        store = self._store(session)
        job = await self._locked(store, user_id, job_id)
        status = JobStatus(job.status)
        if status.is_terminal:
            return await self._view(store, job)
        now = self._deps.clock.now()
        if await self._cancels_at_once(store, user_id, job):
            cancelled = await store.transition(
                job_id,
                JobStatus.CANCELLED,
                IMMEDIATE_CANCEL_SOURCES,
                {"cancel_requested_at": now, "completed_at": now},
            )
            if cancelled is None:
                raise JobNotCancellableError
            await self._record_cancellation(session, store, cancelled, user_id, context)
            return await self._view(store, cancelled)
        requested = await store.request_cancel(job_id, now)
        if requested is None:
            raise JobNotCancellableError
        await store.add_event(NewJobEvent(job_id, "job.cancel_requested", stage=requested.current_stage))
        await self._audit(session, user_id, "job.cancel_requested", job_id, {}, context)
        return await self._view(store, requested)

    async def delete(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, context: AuditContext | None = None
    ) -> None:
        store = self._store(session)
        job = await self._locked(store, user_id, job_id)
        if not JobStatus(job.status).is_terminal:
            raise JobNotDeletableError
        await self._deps.deletion.check(session, user_id, job_id)
        await self._deps.deletion.cleanup(session, user_id, job_id)
        if job.render_id is not None:
            await self._deps.renders.delete_render(session, user_id, job.render_id)
        await store.delete(user_id, job_id)
        await self._deps.checkpoints.purge([job_id])
        await self._audit(session, user_id, "job.deleted", job_id, {"status": job.status}, context)

    async def fail_job(self, session: AsyncSession, job_id: UUID, code: str, message: str) -> bool:
        if ERROR_CODE_PATTERN.fullmatch(code) is None:
            raise ValueError(f"{code!r} is not a valid job error code")
        store = self._store(session)
        job = await store.get_for_pipeline(job_id, lock=True)
        if job is None:
            return False
        failed = await store.transition(
            job_id,
            JobStatus.FAILED,
            sources_for(JobStatus.FAILED),
            {
                "error_code": code,
                "error_message": message[:ERROR_MESSAGE_LIMIT],
                "completed_at": self._deps.clock.now(),
            },
        )
        if failed is None:
            return False
        emit_after_commit(session, lambda: emit_job_outcome("failed"))
        released = await self._release(session, failed)
        await self._deps.settlement.settle(session, job_id, charged=None, released=True)
        await store.add_event(
            NewJobEvent(
                job_id,
                "job.failed",
                stage=failed.current_stage,
                payload=sanitize_payload(
                    "job.failed", {"code": code, "message": message[:ERROR_MESSAGE_LIMIT], "creditsReleased": released}
                ),
            )
        )
        return True

    async def complete_job(self, session: AsyncSession, job_id: UUID, final_duration_ms: int) -> int | None:
        store = self._store(session)
        job = await store.get_for_pipeline(job_id, lock=True)
        if job is None or JobStatus(job.status) not in sources_for(JobStatus.COMPLETED):
            return None
        reservation = await self._deps.credits.active_reservation(
            session, job.user_id, JOB_REF_TYPE, job.id, for_update=True
        )
        charged = await self._settle(session, job, reservation, final_duration_ms)
        completed = await store.transition(
            job_id,
            JobStatus.COMPLETED,
            sources_for(JobStatus.COMPLETED),
            {"credits_charged": charged, "completed_at": self._deps.clock.now()},
        )
        if completed is None:
            return None
        await self._deps.settlement.settle(session, job_id, charged=charged, released=False)
        fallbacks = (await store.fallback_scene_keys([job_id])).get(job_id, [])
        emit_after_commit(session, lambda: emit_job_outcome("completed", fallback_scenes=len(fallbacks)))
        self._deps.on_completed(session, job_id)
        await store.add_event(
            NewJobEvent(
                job_id,
                "job.completed",
                stage=completed.current_stage,
                payload={"creditsCharged": charged, "durationMs": final_duration_ms, "fallbackSceneIds": fallbacks},
            )
        )
        self._deps.events.publish_after_commit(
            session,
            JobCompleted(job_id=job.id, user_id=job.user_id, duration_ms=final_duration_ms, credits_charged=charged),
        )
        return charged

    async def has_active_reservation(self, session: AsyncSession, job_id: UUID) -> bool:
        job = await self._store(session).get_for_pipeline(job_id)
        if job is None:
            return False
        reservation = await self._deps.credits.active_reservation(session, job.user_id, JOB_REF_TYPE, job.id)
        return reservation is not None

    async def finish_cancellation(self, session: AsyncSession, job_id: UUID, reason: str = CANCELLED_BY_USER) -> bool:
        store = self._store(session)
        job = await store.get_for_pipeline(job_id, lock=True)
        if job is None:
            return False
        cancelled = await store.transition(
            job_id,
            JobStatus.CANCELLED,
            sources_for(JobStatus.CANCELLED),
            {"completed_at": self._deps.clock.now()},
        )
        if cancelled is None:
            return False
        emit_after_commit(session, lambda: emit_job_outcome("cancelled"))
        await self._record_cancellation(session, store, cancelled, cancelled.user_id, None, reason)
        return True

    async def _preview_edit(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, request: StoryboardUpdateRequest
    ) -> EditPreview:
        store = self._store(session)
        job = await self._owned(store, user_id, job_id)
        latest = await self._editable_storyboard(store, user_id, job, request.expected_version)
        previous = Storyboard.model_validate(latest.content)
        options = JobOptions.model_validate(job.options)
        limits = await self._deps.settings.storyboard_limits(session)
        edited = preserve_citations(previous, request.content)
        known = set(previous.cited_chunk_ids) | await self._deps.context_factory(session).retrieved_chunk_ids(job_id)
        issues = storyboard_issues(edited, options, limits, known)
        if issues:
            raise StoryboardInvalidError(issue_errors(edited, issues))
        if edited == previous:
            return EditPreview(storyboard_view(latest, options, limits), [])
        return EditPreview(None, changed_texts(previous, edited))

    async def _save_edit(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, request: StoryboardUpdateRequest
    ) -> StoryboardView:
        store = self._store(session)
        locked = await self._locked(store, user_id, job_id)
        current = await self._editable_storyboard(store, user_id, locked, request.expected_version)
        options = JobOptions.model_validate(locked.options)
        limits = await self._deps.settings.storyboard_limits(session)
        edited = preserve_citations(Storyboard.model_validate(current.content), request.content)
        saved = await store.insert_storyboard(
            NewStoryboard(
                job_id=job_id,
                version=current.version + 1,
                origin="user",
                content=edited.model_dump(mode="json", by_alias=True),
            )
        )
        if saved is None:
            raise StoryboardVersionConflictError(current.version + 1)
        await store.add_event(
            NewJobEvent(
                job_id, "storyboard.updated", stage="approval", payload={"version": saved.version, "origin": "user"}
            )
        )
        return storyboard_view(saved, options, limits)

    async def _request_regeneration(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, request: RegenerateRequest
    ) -> JobView:
        store = self._store(session)
        locked = await self._locked(store, user_id, job_id)
        self._require_awaiting_approval(locked)
        latest = await store.latest_storyboard(user_id, job_id)
        if latest is not None and latest.approved_at is not None:
            raise StoryboardNotEditableError
        moved = await store.transition(
            job_id, JobStatus.PLANNING, {JobStatus.AWAITING_APPROVAL}, {"current_stage": "plan"}
        )
        if moved is None:
            raise StoryboardNotEditableError
        await store.add_event(
            NewJobEvent(
                job_id,
                "storyboard.regenerate_requested",
                stage="approval",
                payload={
                    "length": len(request.instructions),
                    "digest": instructions_digest(request.instructions),
                },
            )
        )
        self._deps.dispatch.resume(session, job_id, ResumeKind.REGENERATE, request.instructions)
        return await self._view(store, moved)

    async def _revisable_parent(self, store: JobStore, user_id: UUID, parent_id: UUID, request: ReviseRequest) -> Job:
        parent = await self._owned(store, user_id, parent_id)
        if parent.status != JobStatus.COMPLETED.value:
            raise JobNotRevisableError
        await self._check_scene_ids(store, user_id, parent, request)
        return parent

    async def _source(self, session: AsyncSession, request: JobCreateRequest) -> tuple[JobSource, UUID | None, str]:
        if request.topic_id is not None:
            topic = await self._deps.topics.published(session, request.topic_id)
            if topic is None:
                raise TopicNotFoundError
            return "catalog", topic.id, topic.title
        if request.query is None:
            raise JobOptionsInvalidError("Send a topicId or a query.")
        return "query", None, request.query

    async def _check_scene_ids(self, store: JobStore, user_id: UUID, parent: Job, request: ReviseRequest) -> None:
        if not request.scene_ids:
            return
        row = await store.latest_storyboard(user_id, parent.id)
        known: set[str] = set()
        if row is not None:
            known.update(scene.id for scene in Storyboard.model_validate(row.content).scenes)
        unknown = sorted(set(request.scene_ids) - known)
        if unknown:
            raise JobOptionsInvalidError(f"The video has no scenes {unknown}.")

    async def _admit(
        self,
        session: AsyncSession,
        store: JobStore,
        draft: JobDraft,
        context: AuditContext | None,
        spend: SpendControl,
    ) -> JobView:
        await store.lock_creation(draft.user_id)
        replayed = await store.get_by_key(draft.user_id, draft.idempotency_key)
        if replayed is not None:
            return await self._view(store, replayed)
        limit = await self._deps.settings.max_active_jobs(session)
        if await store.count_active(draft.user_id) >= limit:
            raise TooManyActiveJobsError(limit)
        amount = await self._price(session, draft.options)
        if spend.max_credits is not None and amount > spend.max_credits:
            raise MaxCreditsExceededError(estimate=amount, max_credits=spend.max_credits)
        if self._deps.admission is not None:
            await self._deps.admission.admit(session, draft.user_id, amount)
        job = await store.insert(
            NewJob(
                id=new_id(),
                user_id=draft.user_id,
                source=draft.source,
                topic_id=draft.topic_id,
                parent_job_id=draft.parent_job_id,
                query=draft.query,
                options=draft.options.model_dump(mode="json", by_alias=True),
                credits_estimated=amount,
                credits_reserved=amount,
                idempotency_key=draft.idempotency_key,
            )
        )
        if amount > 0:
            await self._reserve(session, job, amount)
        if spend.on_reserved is not None:
            await spend.on_reserved(session, job.id, amount)
        await store.add_event(NewJobEvent(job.id, "job.created", payload={"creditsReserved": amount}))
        if draft.submission is not None:
            await self._seed(store, job, draft.submission)
        metadata: dict[str, Any] = {"source": draft.source, "creditsReserved": amount}
        if draft.parent_job_id is not None:
            metadata["parentJobId"] = str(draft.parent_job_id)
        if draft.options.custom_render is not None:
            metadata["customRender"] = True
            metadata["autoRepair"] = draft.options.custom_render.auto_repair
        await self._audit(session, draft.user_id, "job.created", job.id, metadata, context)
        self._deps.dispatch.run(session, job.id)
        return job_view(job)

    async def _price(self, session: AsyncSession, options: JobOptions) -> int:
        parameters = await self._deps.settings.charging(session)
        if options.custom_render is None:
            return estimate_for(parameters, options)
        custom = await self._deps.settings.custom_charging(session)
        return custom_estimate_for(parameters, custom, options, auto_repair=options.custom_render.auto_repair)

    async def _seed(self, store: JobStore, job: Job, submission: Submission) -> None:
        storyboard = submission.storyboard
        row = await store.insert_storyboard(
            NewStoryboard(job.id, 1, USER_ORIGIN, storyboard.model_dump(mode="json", by_alias=True))
        )
        if row is None:
            raise StoryboardVersionConflictError(1)
        await store.approve_storyboard(row.id, job.user_id, self._deps.clock.now())
        modules = {module.scene_id: module for module in submission.modules}
        await store.insert_scenes(
            row.id,
            [
                NewScene(
                    scene_key=scene.id,
                    position=scene.position,
                    narration=scene.narration,
                    visual_brief=scene.visual_brief,
                    target_duration_ms=scene.target_duration_ms,
                    module=modules[scene.id].model_dump(mode="json", by_alias=True),
                )
                for scene in storyboard.scenes
            ],
        )
        await store.add_event(
            NewJobEvent(
                job.id,
                "storyboard.ready",
                stage=INTAKE_STAGE,
                payload={"version": row.version, "sceneCount": len(storyboard.scenes)},
            )
        )

    async def _reserve(self, session: AsyncSession, job: Job, amount: int) -> None:
        try:
            await self._deps.credits.reserve(
                session,
                ReserveCommand(job.user_id, amount, JOB_REF_TYPE, job.id, reserve_key(job.id), JOB_RESERVATION_TTL),
            )
        except InsufficientCreditsError as error:
            raise JobInsufficientCreditsError(available=error.available, required=error.required) from None

    async def _settle(
        self, session: AsyncSession, job: Job, reservation: ReservationView | None, final_duration_ms: int
    ) -> int:
        if reservation is None:
            if job.credits_reserved > 0:
                raise_alert(RESERVATION_LOST_ALERT, job_id=str(job.id))
            return 0
        charged = await self._charge(session, job, final_duration_ms, reservation.amount)
        try:
            await self._deps.credits.commit(session, reservation.id, charged, commit_key(job.id))
        except ReservationNotActiveError:
            raise_alert(RESERVATION_LOST_ALERT, job_id=str(job.id))
            return 0
        return charged

    async def _charge(self, session: AsyncSession, job: Job, final_duration_ms: int, reserved: int) -> int:
        if reserved <= 0:
            return 0
        parameters = await self._deps.settings.charging(session)
        options = JobOptions.model_validate(job.options)
        if options.custom_render is not None:
            return custom_charge_for(
                parameters,
                await self._deps.settings.custom_charging(session),
                final_duration_ms,
                len(options.aspects),
                options.voice_is_cloned,
                reserved=reserved,
                auto_repair=options.custom_render.auto_repair,
            )
        priced = web_search_priced(options)
        searched = priced and await self._deps.context_factory(session).web_searched(job.id)
        return charge_for(
            parameters,
            final_duration_ms,
            len(options.aspects),
            options.voice_is_cloned,
            charge_cap(parameters, reserved, web_search_priced=priced, searched=searched),
            web_search=searched,
            preview=options.preview,
        )

    async def _release(self, session: AsyncSession, job: Job) -> int:
        reservation = await self._deps.credits.active_reservation(session, job.user_id, JOB_REF_TYPE, job.id)
        if reservation is None:
            return 0
        try:
            await self._deps.credits.release(session, reservation.id, release_key(job.id))
        except (ReservationNotActiveError, ReservationNotFoundError):
            return 0
        return reservation.amount

    async def _record_cancellation(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: JobStore,
        job: Job,
        user_id: UUID,
        context: AuditContext | None,
        reason: str = CANCELLED_BY_USER,
    ) -> None:
        released = await self._release(session, job)
        await self._deps.settlement.settle(session, job.id, charged=None, released=True)
        await store.add_event(
            NewJobEvent(
                job.id,
                "job.cancelled",
                stage=job.current_stage,
                payload={"code": reason, "creditsReleased": released},
            )
        )
        if reason == CANCELLED_BY_USER:
            await self._audit(session, user_id, "job.cancelled", job.id, {"creditsReleased": released}, context)
            return
        await self._audit_system(session, "job.cancelled", job.id, {"creditsReleased": released, "reason": reason})

    async def _cancels_at_once(self, store: JobStore, user_id: UUID, job: Job) -> bool:
        status = JobStatus(job.status)
        if status not in IMMEDIATE_CANCEL_SOURCES:
            return False
        if status is JobStatus.QUEUED:
            return True
        latest = await store.latest_storyboard(user_id, job.id)
        return latest is None or latest.approved_at is None

    async def _editable_storyboard(
        self, store: JobStore, user_id: UUID, job: Job, expected_version: int
    ) -> StoryboardRow:
        self._require_awaiting_approval(job)
        latest = await store.latest_storyboard(user_id, job.id)
        if latest is None:
            raise StoryboardNotFoundError
        if latest.approved_at is not None:
            raise StoryboardNotEditableError
        if latest.version != expected_version:
            raise StoryboardVersionConflictError(latest.version)
        return latest

    @staticmethod
    def _require_awaiting_approval(job: Job) -> None:
        if job.status != JobStatus.AWAITING_APPROVAL.value:
            raise StoryboardNotEditableError

    async def _owned(self, store: JobStore, user_id: UUID, job_id: UUID) -> Job:
        job = await store.get_owned(user_id, job_id)
        if job is None:
            raise JobNotFoundError
        return job

    async def _locked(self, store: JobStore, user_id: UUID, job_id: UUID) -> Job:
        job = await store.get_owned(user_id, job_id, lock=True)
        if job is None:
            raise JobNotFoundError
        return job

    async def _view(self, store: JobStore, job: Job) -> JobView:
        if job.status != JobStatus.COMPLETED.value:
            return job_view(job)
        return job_view(job, (await store.fallback_scene_keys([job.id])).get(job.id, ()))

    async def _audit_system(self, session: AsyncSession, action: str, job_id: UUID, metadata: dict[str, Any]) -> None:
        await self._deps.audit(
            session,
            AuditEvent(
                action=action,
                actor_type=ActorType.SYSTEM,
                target_type=AUDIT_TARGET,
                target_id=str(job_id),
                metadata=metadata,
            ),
            None,
        )

    async def _audit(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        user_id: UUID,
        action: str,
        job_id: UUID,
        metadata: dict[str, Any],
        context: AuditContext | None,
    ) -> None:
        await self._deps.audit(
            session,
            AuditEvent(
                action=action,
                actor_type=ActorType.USER,
                actor_user_id=user_id,
                target_type=AUDIT_TARGET,
                target_id=str(job_id),
                metadata=metadata,
            ),
            context,
        )
