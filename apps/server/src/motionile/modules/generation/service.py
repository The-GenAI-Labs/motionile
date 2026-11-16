import re
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any, Final, Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.alerts import raise_alert
from motionile.core.clock import Clock
from motionile.core.errors import AppError, FieldError
from motionile.core.events import EventBus
from motionile.core.ids import new_id
from motionile.core.metrics import emit_after_commit, emit_job_outcome
from motionile.core.pagination import Cursor
from motionile.engine.ai.byom import SubmissionProblem, coverage_problems, estimated_narration, total_rate_warnings
from motionile.engine.ai.citations import preserve_citations
from motionile.engine.ai.claims import ClaimInputs, QuoteInput
from motionile.engine.ai.formats import fields_text, quotes_of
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
from motionile.engine.ai.nodes.styles import tokens_of_skill
from motionile.engine.ai.ports import JobSource, LoadedSkill, RuntimeAssetCatalog
from motionile.engine.ai.scenes.composer import ComposeError, compose
from motionile.engine.ai.scenes.models import ComposableModule
from motionile.engine.ai.scenes.style_tokens import StyleTokens, style_tokens_for
from motionile.engine.ai.scenes.versions import JobWeight, job_weight, parse_scene_module
from motionile.engine.ai.skills.loader import shipped_format_specs
from motionile.engine.ai.storyboard import MediaLimits, Storyboard
from motionile.engine.ai.storyboard_v3 import ClaimSource, StoryboardV3
from motionile.engine.ai.storyboards import AnyStoryboard, read_storyboard
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.render.models import Aspect
from motionile.engine.safety import ContentSafety, SafetyVerdict, SubjectType, TextSubject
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
from motionile.modules.generation.charging import (
    ChargingParameters,
    CompletionFacts,
    charge_cap,
    charge_for,
    charged_duration_ms,
    custom_charge_for,
    media_credits,
)
from motionile.modules.generation.check_gateway import CheckTimedOutError
from motionile.modules.generation.context_repository import JobContextStore, SqlJobContextRepository
from motionile.modules.generation.deletion import JobDeletionHooks, job_deletion_hooks
from motionile.modules.generation.edits import changed_texts, instructions_digest, storyboard_texts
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
    PinnedSkillsUnfitError,
    StoryboardInvalidError,
    StoryboardNotEditableError,
    StoryboardNotFoundError,
    StoryboardVersionConflictError,
    SubmissionInvalidError,
    TooManyActiveJobsError,
    TopicNotFoundError,
)
from motionile.modules.generation.feedback_repository import FeedbackStore, SqlFeedbackRepository
from motionile.modules.generation.library_policy import RenderCaps, curated_slugs
from motionile.modules.generation.lookups import SqlUploadChecks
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
    SceneMediaRow,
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
    JobMediaSummaryView,
    JobOptionsRequest,
    JobView,
    MediaRequestSummaryView,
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
    StaticPolicy,
    aspect_problems,
    custom_inputs,
    custom_key,
    guide_view,
    module_static_problems,
    own_style_problem,
    preflight_scope,
    problem_for_compose,
    refusal_problems,
    runtime_problems,
    scene_report,
    storyboard_checks,
    storyboard_report,
    style_problems,
    submission_problems,
    submission_texts,
    with_custom_card,
)
from motionile.modules.generation.views import (
    FormatExpectation,
    JobContext,
    claims_of,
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
from motionile.modules.safety import ContentHeldError, raise_for_verdict

JOB_REF_TYPE = "job"
AUDIT_TARGET = "job"
ERROR_CODE_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
ERROR_MESSAGE_LIMIT = 2_000
CANCELLED_BY_USER = "cancelled_by_user"
RESERVATION_LOST_ALERT = "generation.reservation_lost"
IMMEDIATE_CANCEL_SOURCES = frozenset({JobStatus.QUEUED, JobStatus.AWAITING_APPROVAL, JobStatus.HELD})
USER_ORIGIN = "user"
INTAKE_STAGE = "intake"
HELD_EVENT: Final = "job.held"
RELEASED_EVENT: Final = "job.released"
HOLD_STAGE: Final = "safety_review"
REVIEW_REJECTED_CODE: Final = "safety_review_rejected"
REVIEW_REJECTED_MESSAGE: Final = "A safety review did not approve this video, so it was stopped."
REVIEW_EXPIRED_CODE: Final = "safety_review_expired"
REVIEW_EXPIRED_MESSAGE: Final = "The safety review of this video did not finish in time, so it was stopped."
RESUME_BY_RUN: Final = "run"
RESUME_BY_CHECKPOINT: Final = "checkpoint"
HOLD_SOURCES = frozenset({JobStatus.PLANNING, JobStatus.GENERATING})
EDIT_TEXT_SEPARATOR: Final = "\n"
ADMISSION_TEXT_SEPARATOR: Final = "\n\n"

type HoldResume = Literal["planning", "voicing"]

type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[UUID]]
type StoreFactory = Callable[[AsyncSession], JobStore]
type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type ContextFactory = Callable[[AsyncSession], JobContextStore]
type FeedbackFactory = Callable[[AsyncSession], FeedbackStore]
type CompletionHook = Callable[[AsyncSession, UUID], None]


class UploadChecks(Protocol):
    async def owned_uploads(self, session: AsyncSession, user_id: UUID, asset_ids: Sequence[UUID]) -> set[UUID]: ...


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


class UserStyleLoader(Protocol):
    async def load(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadedSkill]: ...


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
    safety: ContentSafety | None = None
    uploads: UploadChecks = field(default_factory=SqlUploadChecks)
    render_caps: RenderCaps = field(default_factory=RenderCaps)
    runtime_assets: RuntimeAssetCatalog | None = None
    user_styles: UserStyleLoader | None = None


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
    modules: tuple[ComposableModule, ...]


def quoted_scenes(request: QuoteRequest) -> Sequence[ComposableModule]:
    return request.scenes if isinstance(request, CustomQuoteRequest) else ()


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
    job_id: UUID = field(default_factory=new_id)
    held_review_id: UUID | None = None
    held: bool = False


@dataclass(frozen=True, slots=True)
class HoldRecord:
    review_id: UUID | None
    resume_to: JobStatus
    by_run: bool


def hold_target(status: JobStatus) -> HoldResume:
    return "planning" if status is JobStatus.PLANNING else "voicing"


def hold_record(payload: dict[str, Any] | None) -> HoldRecord | None:
    if payload is None:
        return None
    review = payload.get("reviewId")
    resume_to = JobStatus.VOICING if payload.get("resumeTo") == "voicing" else JobStatus.PLANNING
    return HoldRecord(
        review_id=UUID(review) if isinstance(review, str) else None,
        resume_to=resume_to,
        by_run=payload.get("resume") == RESUME_BY_RUN,
    )


def media_summary(options: JobOptions, rows: Sequence[SceneMediaRow]) -> JobMediaSummaryView | None:
    if not rows and options.media == "none":
        return None
    items = [
        MediaRequestSummaryView.model_validate(
            {
                "scene_id": row.scene_key,
                "request_id": row.request_key,
                "role": row.role,
                "status": row.status,
                "source": row.source,
                "failure_code": row.failure_code,
            }
        )
        for row in rows
    ]
    ready = [item for item in items if item.status == "ready"]
    return JobMediaSummaryView(
        option=options.media,
        generated_images_reserved=options.generated_images_reserved,
        requested=len(items),
        ready=len(ready),
        fallback=sum(1 for item in items if item.status == "fallback"),
        generated=sum(1 for item in ready if item.source == "generated"),
        stock=sum(1 for item in ready if item.source == "stock"),
        uploaded=sum(1 for item in ready if item.source == "user_upload"),
        items=items,
    )


def edit_claim_inputs(query: str, options: JobOptions, previous: AnyStoryboard, edited: AnyStoryboard) -> ClaimInputs:
    parts = [query]
    if options.format_fields is not None:
        parts.append(fields_text(options.format_fields))
    parts.extend(sorted(storyboard_texts(previous)))
    parts.extend(changed_texts(previous, edited))
    corpus = "\n".join(parts)
    references = {claim.source_ref for claim in claims_of(previous) if claim.source_ref is not None}
    web = {
        claim.source_ref: corpus
        for claim in claims_of(previous)
        if claim.source is ClaimSource.WEB_SOURCE and claim.source_ref is not None
    }
    chunks = {reference: corpus for reference in references if reference not in web}
    chunks.update({str(chunk_id): corpus for chunk_id in previous.cited_chunk_ids})
    quotes = tuple(QuoteInput(quote.text, quote.speaker) for quote in quotes_of(options.format_fields))
    return ClaimInputs(user_text=corpus, chunks=chunks, web=web, quotes=quotes)


def admission_text(query: str | None, options: JobOptions) -> str | None:
    parts = [query] if query is not None else []
    if options.format_fields is not None:
        parts.append(fields_text(options.format_fields))
    return ADMISSION_TEXT_SEPARATOR.join(parts) if parts else None


def uploaded_asset_ids(storyboard: AnyStoryboard) -> list[UUID]:
    if not isinstance(storyboard, StoryboardV3):
        return []
    return sorted(
        {
            request.selection.asset_id
            for scene in storyboard.scenes
            for request in scene.media_requests
            if request.selection.kind == "upload" and request.selection.asset_id is not None
        }
    )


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
        generated_image_credits=parameters.generated_image_credits,
        library_weight_percent=parameters.library_weight_percent,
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
        await self._screen_fields(user_id, options)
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
            video_type=options.video_type,
            media=options.media,
            media_credits=media_credits(parameters, options.generated_images_reserved),
            generated_images_reserved=options.generated_images_reserved,
            brand_profile_id=options.brand_profile_id,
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
            weight = await self._submitted_weight(session, quoted_scenes(request))
            amount = custom_estimate_for(
                parameters, custom, options, auto_repair=auto_repair_of(options), weight=weight
            )
            repair_credits = amount - custom_estimate_for(parameters, custom, options, auto_repair=False, weight=weight)
            custom_parameters = CustomChargingParametersView(
                base_credits=custom.base_credits,
                credits_per_second=custom.credits_per_second,
                repair_percent=custom.repair_percent,
                extra_aspect_percent=parameters.extra_aspect_percent,
                cloned_voice_premium=parameters.cloned_voice_premium,
                library_weight_percent=parameters.library_weight_percent,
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
            options = await resolver.resolve(session, user_id, OptionInputs.from_request(request.options))
            await self._screen_fields(user_id, options)
            return options
        if isinstance(request, CustomQuoteRequest):
            quoted = request.options
            inputs = OptionInputs(
                duration_seconds=quoted.duration_seconds,
                aspects=list(quoted.aspects),
                voice_id=quoted.voice_id,
                review_storyboard=False,
                web_search=quoted.web_search,
                pinned_skill_ids=[],
                show_sources_card=False,
                custom=True,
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
        job_id = new_id()
        text = admission_text(query if source == "query" else None, options)
        verdict = None
        if text is not None:
            verdict = await self._screen(TextSubject(SubjectType.QUERY, text, user_id, subject_id=job_id))
        draft = JobDraft(
            user_id,
            source,
            topic_id,
            None,
            query,
            options,
            scoped_key,
            job_id=job_id,
            held_review_id=verdict.review_id if verdict is not None else None,
            held=verdict is not None and verdict.held,
        )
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
        job_id = new_id()
        verdict = await self._screen(
            TextSubject(SubjectType.REVISION_INSTRUCTION, request.instructions, user_id, subject_id=job_id)
        )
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
                job_id=job_id,
                held_review_id=verdict.review_id if verdict is not None else None,
                held=verdict is not None and verdict.held,
            )
            return await self._admit(session, store, draft, context, SpendControl(max_credits, on_reserved))

    async def validate_storyboard(
        self, transaction: Transaction, user_id: UUID, request: StoryboardValidationRequest
    ) -> StoryboardValidationReport:
        storyboard = request.storyboard
        inputs = custom_inputs(
            storyboard, CustomRenderOptions(source_ids=request.source_ids, style_skill_id=request.style_skill_id)
        )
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
            policy = await self._static_policy(session)
        tokens, style = await self._submitted_style(transaction, user_id, storyboard, request.style_skill_id)
        problems = [
            *coverage_problems(storyboard, modules),
            *aspect_problems(storyboard, aspect),
            *style,
            *runtime_problems(modules, policy),
        ]
        if problems or tokens is None or module_static_problems(modules, policy):
            return scene_report(storyboard, modules, aspect, problems, SandboxResult("not_run"), policy=policy)
        try:
            html = compose(modules, storyboard, tokens)
        except ComposeError as error:
            problems.append(problem_for_compose(str(error)))
            return scene_report(storyboard, modules, aspect, problems, SandboxResult("not_run"), policy=policy)
        sandbox = await self._sandbox(user_id, html, aspect, estimated_narration(storyboard, limits))
        return scene_report(storyboard, modules, aspect, problems, sandbox, policy=policy)

    async def _submitted_style(
        self, transaction: Transaction, user_id: UUID, storyboard: Storyboard, skill_id: UUID | None
    ) -> tuple[StyleTokens | None, list[SubmissionProblem]]:
        if skill_id is None:
            return style_tokens_for(storyboard.style_skill), style_problems(storyboard)
        try:
            async with transaction() as session:
                pin = await self._deps.options.custom_style(session, user_id, skill_id, storyboard.style_skill)
        except PinnedSkillsUnfitError as error:
            return None, [own_style_problem(error.reason)]
        loader = self._deps.user_styles
        loaded = await loader.load(user_id, [pin.version_id]) if loader is not None else []
        skill = next((item for item in loaded if item.summary.slug == pin.slug), None)
        tokens = tokens_of_skill(skill) if skill is not None else None
        return tokens, [] if tokens is not None else [own_style_problem("style_tokens_invalid")]

    async def _static_policy(self, session: AsyncSession) -> StaticPolicy:
        libraries = await self._deps.settings.library_policy(session, self._deps.render_caps)
        return StaticPolicy(
            budgets=libraries.budgets,
            runtime_assets=await curated_slugs(self._deps.runtime_assets),
            runtime_one_two=libraries.enabled,
        )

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
            policy = await self._static_policy(session)
        problems = submission_problems(storyboard, modules, limits, allowed, auto_repair=auto_repair, policy=policy)
        storyboard = with_custom_card(storyboard, options, limits)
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

    async def _screen(self, subject: TextSubject) -> SafetyVerdict | None:
        safety = self._deps.safety
        if safety is None:
            return None
        verdict = await safety.check_text(subject)
        if verdict.blocked:
            raise_for_verdict(verdict)
        return verdict

    async def _screen_fields(self, user_id: UUID, options: JobOptions) -> None:
        text = admission_text(None, options)
        if text is not None:
            await self._screen(TextSubject(SubjectType.QUERY, text, user_id))

    async def _screen_awaiting(self, subject: TextSubject) -> None:
        verdict = await self._screen(subject)
        if verdict is not None and verdict.held:
            raise ContentHeldError(extensions={"reviewId": str(verdict.review_id)} if verdict.review_id else None)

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
        view = await self._view(store, job, session)
        return detail_view(view, await self._job_context(session, store, user_id, job))

    async def _job_context(self, session: AsyncSession, store: JobStore, user_id: UUID, job: Job) -> JobContext:
        context = self._deps.context_factory(session)
        row = await store.latest_storyboard(user_id, job.id)
        storyboard = read_storyboard(row.content) if row is not None else None
        resolved = await context.citations(user_id, storyboard.cited_chunk_ids if storyboard is not None else [])
        feedback = await self._deps.feedback_factory(session).get(user_id, job.id)
        options = JobOptions.model_validate(job.options)
        return JobContext(
            memories=await context.used_memories(user_id, job.id),
            sources=await context.used_sources(user_id, job.id),
            skills=await context.used_skills(user_id, job.id),
            citations=scene_citations(storyboard, resolved),
            searched=await context.web_searched(job.id),
            feedback=feedback_view(feedback) if feedback is not None else None,
            validation=validation_view(job),
            claims=claims_of(storyboard),
            media=media_summary(options, await store.scene_media(user_id, job.id)),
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
        held = any(job.status == JobStatus.HELD.value for job in shown)
        hold_hours = await self._deps.settings.review_hold_hours(session) if held else None
        return JobsPage([job_view(job, fallbacks.get(job.id, ()), hold_hours=hold_hours) for job in shown], next_cursor)

    async def video_of_render(self, session: AsyncSession, render_id: UUID) -> tuple[UUID, UUID] | None:
        job = await self._store(session).job_of_render(render_id)
        return (job.id, job.user_id) if job is not None else None

    async def storyboard_titles(self, session: AsyncSession, user_id: UUID, job_ids: Sequence[UUID]) -> dict[UUID, str]:
        return await self._store(session).storyboard_titles(user_id, job_ids)

    async def storyboard(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> StoryboardView:
        store = self._store(session)
        job = await self._owned(store, user_id, job_id)
        row = await store.latest_storyboard(user_id, job_id)
        if row is None:
            raise StoryboardNotFoundError
        limits = await self._deps.settings.storyboard_limits(session)
        options = JobOptions.model_validate(job.options)
        content = read_storyboard(row.content)
        shaped = await self._format_expectation(session, job.query, options, content, content)
        return storyboard_view(row, options, limits, shaped)

    async def update_storyboard(
        self, transaction: Transaction, user_id: UUID, job_id: UUID, request: StoryboardUpdateRequest
    ) -> StoryboardView:
        async with transaction() as session:
            preview = await self._preview_edit(session, user_id, job_id, request)
        if preview.unchanged is not None:
            return preview.unchanged
        if preview.texts:
            require_allowed(await self._deps.edit_guard.check_edit(user_id, job_id, preview.texts))
            await self._screen_awaiting(
                TextSubject(
                    SubjectType.STORYBOARD_EDIT,
                    EDIT_TEXT_SEPARATOR.join(preview.texts),
                    user_id,
                    job_id=job_id,
                    subject_id=job_id,
                )
            )
        async with transaction() as session:
            return await self._save_edit(session, user_id, job_id, request)

    async def regenerate(
        self, transaction: Transaction, user_id: UUID, job_id: UUID, request: RegenerateRequest
    ) -> JobView:
        async with transaction() as session:
            self._require_awaiting_approval(await self._owned(self._store(session), user_id, job_id))
        require_allowed(await self._deps.edit_guard.check_instructions(user_id, job_id, request.instructions))
        await self._screen_awaiting(
            TextSubject(
                SubjectType.REVISION_INSTRUCTION, request.instructions, user_id, job_id=job_id, subject_id=job_id
            )
        )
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

    async def complete_job(
        self,
        session: AsyncSession,
        job_id: UUID,
        final_duration_ms: int,
        *,
        outcome: CompletionFacts | None = None,
    ) -> int | None:
        facts = outcome or CompletionFacts()
        store = self._store(session)
        job = await store.get_for_pipeline(job_id, lock=True)
        if job is None or JobStatus(job.status) not in sources_for(JobStatus.COMPLETED):
            return None
        reservation = await self._deps.credits.active_reservation(
            session, job.user_id, JOB_REF_TYPE, job.id, for_update=True
        )
        charged = await self._settle(session, job, reservation, final_duration_ms, facts)
        values: dict[str, Any] = {"credits_charged": charged, "completed_at": self._deps.clock.now()}
        if facts.ai_disclosure is not None:
            values["ai_disclosure"] = facts.ai_disclosure.value
        completed = await store.transition(job_id, JobStatus.COMPLETED, sources_for(JobStatus.COMPLETED), values)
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

    async def hold_job(
        self,
        session: AsyncSession,
        job_id: UUID,
        *,
        review_id: UUID | None = None,
        resume: HoldResume | None = None,
    ) -> bool:
        store = self._store(session)
        job = await store.get_for_pipeline(job_id, lock=True)
        if job is None or JobStatus(job.status) not in HOLD_SOURCES:
            return False
        target = resume or hold_target(JobStatus(job.status))
        held = await store.transition(job_id, JobStatus.HELD, HOLD_SOURCES, {})
        if held is None:
            return False
        await self._record_hold(store, held, review_id, target, by_run=False)
        return True

    async def resolve_hold(self, session: AsyncSession, job_id: UUID, review_id: UUID, *, approved: bool) -> bool:
        store = self._store(session)
        job = await store.get_for_pipeline(job_id, lock=True)
        if job is None or job.status != JobStatus.HELD.value:
            return False
        latest = await store.latest_event(job_id, HELD_EVENT)
        record = hold_record(latest.payload if latest is not None else None)
        if record is None or (record.review_id is not None and record.review_id != review_id):
            return False
        if not approved:
            return await self.fail_job(session, job_id, REVIEW_REJECTED_CODE, REVIEW_REJECTED_MESSAGE)
        released = await store.transition(job_id, record.resume_to, {JobStatus.HELD}, {})
        if released is None:
            return False
        await store.add_event(
            NewJobEvent(
                job_id,
                RELEASED_EVENT,
                stage=HOLD_STAGE,
                payload={"reviewId": str(review_id), "resumeTo": record.resume_to.value},
            )
        )
        if record.by_run:
            self._deps.dispatch.run(session, job_id)
        else:
            self._deps.dispatch.resume(session, job_id, ResumeKind.RELEASE, None)
        return True

    async def expire_hold(self, session: AsyncSession, job_id: UUID) -> bool:
        store = self._store(session)
        job = await store.get_for_pipeline(job_id, lock=True)
        if job is None or job.status != JobStatus.HELD.value:
            return False
        return await self.fail_job(session, job_id, REVIEW_EXPIRED_CODE, REVIEW_EXPIRED_MESSAGE)

    async def _record_hold(
        self, store: JobStore, job: Job, review_id: UUID | None, target: HoldResume, *, by_run: bool
    ) -> None:
        payload: dict[str, Any] = {
            "resumeTo": target,
            "resume": RESUME_BY_RUN if by_run else RESUME_BY_CHECKPOINT,
        }
        if review_id is not None:
            payload["reviewId"] = str(review_id)
        await store.add_event(NewJobEvent(job.id, HELD_EVENT, stage=HOLD_STAGE, payload=payload))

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
        previous = read_storyboard(latest.content)
        options = JobOptions.model_validate(job.options)
        limits = await self._deps.settings.storyboard_limits(session)
        edited = self._edited(previous, request.content)
        known = set(previous.cited_chunk_ids) | await self._deps.context_factory(session).retrieved_chunk_ids(job_id)
        shaped = await self._format_expectation(session, job.query, options, previous, edited)
        issues = storyboard_issues(edited, options, limits, known, shaped)
        if issues:
            raise StoryboardInvalidError(issue_errors(edited, issues))
        await self._check_uploads(session, user_id, edited)
        if edited == previous:
            return EditPreview(storyboard_view(latest, options, limits, shaped), [])
        return EditPreview(None, changed_texts(previous, edited))

    @staticmethod
    def _edited(previous: AnyStoryboard, content: Storyboard | StoryboardV3) -> AnyStoryboard:
        if isinstance(previous, StoryboardV3) != isinstance(content, StoryboardV3):
            raise StoryboardInvalidError(
                [
                    FieldError(
                        field="content.version",
                        message=f"Keep the storyboard at version {previous.version}.",
                        type="storyboard_version",
                    )
                ]
            )
        return preserve_citations(previous, content)

    async def _check_uploads(self, session: AsyncSession, user_id: UUID, storyboard: AnyStoryboard) -> None:
        wanted = uploaded_asset_ids(storyboard)
        if not wanted:
            return
        owned = await self._deps.uploads.owned_uploads(session, user_id, wanted)
        missing = [asset_id for asset_id in wanted if asset_id not in owned]
        if missing:
            raise StoryboardInvalidError(
                [
                    FieldError(
                        field="content.scenes",
                        message="A media selection names an upload that is not one of your ready scene images.",
                        type="upload_not_found",
                    )
                ]
            )

    async def _format_expectation(
        self,
        session: AsyncSession,
        query: str,
        options: JobOptions,
        previous: AnyStoryboard,
        edited: AnyStoryboard,
    ) -> FormatExpectation | None:
        if not isinstance(edited, StoryboardV3):
            return None
        spec = shipped_format_specs().get(options.video_type)
        media = await self._deps.settings.media_limits(session)
        allowed = media.max_requests_per_job if media.enabled and options.media != "none" else 0
        cap = MediaLimits(allowed).cap_for(spec)
        return FormatExpectation(
            spec=spec, claim_inputs=edit_claim_inputs(query, options, previous, edited), media_cap=cap
        )

    async def _save_edit(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, request: StoryboardUpdateRequest
    ) -> StoryboardView:
        store = self._store(session)
        locked = await self._locked(store, user_id, job_id)
        current = await self._editable_storyboard(store, user_id, locked, request.expected_version)
        options = JobOptions.model_validate(locked.options)
        limits = await self._deps.settings.storyboard_limits(session)
        previous = read_storyboard(current.content)
        edited = self._edited(previous, request.content)
        shaped = await self._format_expectation(session, locked.query, options, previous, edited)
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
        return storyboard_view(saved, options, limits, shaped)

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
            known.update(scene.id for scene in read_storyboard(row.content).scenes)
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
        weight = None if draft.submission is None else await self._submitted_weight(session, draft.submission.modules)
        amount = await self._price(session, draft.options, weight)
        if spend.max_credits is not None and amount > spend.max_credits:
            raise MaxCreditsExceededError(estimate=amount, max_credits=spend.max_credits)
        if self._deps.admission is not None:
            await self._deps.admission.admit(session, draft.user_id, amount)
        job = await store.insert(
            NewJob(
                id=draft.job_id,
                user_id=draft.user_id,
                source=draft.source,
                topic_id=draft.topic_id,
                parent_job_id=draft.parent_job_id,
                query=draft.query,
                options=draft.options.model_dump(mode="json", by_alias=True),
                credits_estimated=amount,
                credits_reserved=amount,
                idempotency_key=draft.idempotency_key,
                brand_profile_id=draft.options.brand_profile_id,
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
        if draft.held:
            metadata["held"] = True
        await self._audit(session, draft.user_id, "job.created", job.id, metadata, context)
        if draft.held:
            return job_view(await self._hold_at_admission(store, job, draft.held_review_id))
        self._deps.dispatch.run(session, job.id)
        return job_view(job)

    async def _hold_at_admission(self, store: JobStore, job: Job, review_id: UUID | None) -> Job:
        planning = await store.transition(job.id, JobStatus.PLANNING, {JobStatus.QUEUED}, {"current_stage": HOLD_STAGE})
        held = await store.transition(job.id, JobStatus.HELD, {JobStatus.PLANNING}, {}) if planning else None
        if held is None:
            raise JobOptionsInvalidError("The video could not be held for review.")
        await self._record_hold(store, held, review_id, "planning", by_run=True)
        return held

    async def _price(self, session: AsyncSession, options: JobOptions, weight: JobWeight | None = None) -> int:
        parameters = await self._deps.settings.charging(session)
        if options.custom_render is None:
            return estimate_for(parameters, options)
        custom = await self._deps.settings.custom_charging(session)
        return custom_estimate_for(
            parameters, custom, options, auto_repair=options.custom_render.auto_repair, weight=weight
        )

    async def _max_job_weight(self, session: AsyncSession) -> int:
        policy = await self._deps.settings.library_policy(session, self._deps.render_caps)
        return policy.budgets.max_job_weight

    async def _submitted_weight(self, session: AsyncSession, modules: Sequence[ComposableModule]) -> JobWeight | None:
        if not modules:
            return None
        return job_weight(modules).capped(await self._max_job_weight(session))

    async def _stored_weight(self, session: AsyncSession, job: Job) -> JobWeight:
        rows = await self._store(session).scenes(job.user_id, job.id)
        latest = [row for row in rows if row.storyboard_id == rows[0].storyboard_id] if rows else []
        modules = [parse_scene_module(row.module) for row in latest if row.module is not None]
        weight = job_weight(modules).with_missing(len(latest) - len(modules))
        return weight.capped(await self._max_job_weight(session))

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
                    module=modules[scene.id].model_dump(mode="json", by_alias=True) if scene.id in modules else None,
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
        self,
        session: AsyncSession,
        job: Job,
        reservation: ReservationView | None,
        final_duration_ms: int,
        facts: CompletionFacts,
    ) -> int:
        if reservation is None:
            if job.credits_reserved > 0:
                raise_alert(RESERVATION_LOST_ALERT, job_id=str(job.id))
            return 0
        charged = await self._charge(session, job, final_duration_ms, reservation.amount, facts)
        try:
            await self._deps.credits.commit(session, reservation.id, charged, commit_key(job.id))
        except ReservationNotActiveError:
            raise_alert(RESERVATION_LOST_ALERT, job_id=str(job.id))
            return 0
        return charged

    async def _charge(
        self, session: AsyncSession, job: Job, final_duration_ms: int, reserved: int, facts: CompletionFacts
    ) -> int:
        if reserved <= 0:
            return 0
        parameters = await self._deps.settings.charging(session)
        options = JobOptions.model_validate(job.options)
        final_duration_ms = charged_duration_ms(final_duration_ms, facts.brand_ms)
        priced = web_search_priced(options)
        searched = priced and await self._deps.context_factory(session).web_searched(job.id)
        if options.custom_render is not None:
            return custom_charge_for(
                parameters,
                await self._deps.settings.custom_charging(session),
                charged_duration_ms(final_duration_ms, facts.card_ms),
                len(options.aspects),
                options.voice_is_cloned,
                reserved=charge_cap(parameters, reserved, web_search_priced=priced, searched=searched),
                auto_repair=options.custom_render.auto_repair,
                weight=await self._stored_weight(session, job),
                web_search=searched,
            )
        return charge_for(
            parameters,
            final_duration_ms,
            len(options.aspects),
            options.voice_is_cloned,
            charge_cap(parameters, reserved, web_search_priced=priced, searched=searched),
            web_search=searched,
            preview=options.preview,
            generated_images=min(facts.generated_images, options.generated_images_reserved),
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

    async def _view(self, store: JobStore, job: Job, session: AsyncSession | None = None) -> JobView:
        if job.status == JobStatus.HELD.value and session is not None:
            return job_view(job, hold_hours=await self._deps.settings.review_hold_hours(session))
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
