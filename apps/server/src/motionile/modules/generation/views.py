from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal, cast
from uuid import UUID

from pydantic import TypeAdapter, ValidationError

from motionile.core.errors import FieldError
from motionile.engine.ai.claims import ClaimInputs
from motionile.engine.ai.formats import FormatSpec
from motionile.engine.ai.job_options import JobOptions, JobStatus
from motionile.engine.ai.ports import JobSource
from motionile.engine.ai.storyboard import (
    MediaLimits,
    StoryboardExpectation,
    StoryboardIssue,
    StoryboardLimits,
)
from motionile.engine.ai.storyboard_v3 import Claim, StoryboardV3
from motionile.engine.ai.storyboards import AnyStoryboard, read_storyboard, validate_any_storyboard
from motionile.engine.provenance import AiDisclosure
from motionile.modules.generation.context_repository import (
    CitationRow,
    UsedMemoryRow,
    UsedSkillRow,
    UsedSourceRow,
)
from motionile.modules.generation.messages import describe_error
from motionile.modules.generation.models import Job, JobFeedback
from motionile.modules.generation.models import Storyboard as StoryboardRow
from motionile.modules.generation.schemas import (
    CitationView,
    CustomRenderView,
    FeedbackView,
    JobDetailView,
    JobHoldView,
    JobMediaSummaryView,
    JobOptionsView,
    JobValidationView,
    JobView,
    OnScreenLimitView,
    RevisionView,
    SceneCitationsView,
    StoryboardLimitsView,
    StoryboardView,
    UsedMemoryView,
    UsedSkillView,
    UsedSourceView,
    ValidationIssueView,
    WebSearchSummaryView,
)

CONTENT_FIELD = "content"
EXCERPT_CHARS = 240
VALIDATION_REPORT = "validation"
MAX_REPORTED_ISSUES = 100
HOLD_REASON: Literal["safety_review"] = "safety_review"
JOB_SOURCES: TypeAdapter[JobSource] = TypeAdapter(JobSource)


def job_source(value: str) -> JobSource:
    return JOB_SOURCES.validate_python(value)


def options_view(options: JobOptions) -> JobOptionsView:
    revision = options.revision
    return JobOptionsView(
        duration_seconds=options.duration_seconds,
        aspects=options.aspects,
        style=options.style,
        voice_id=options.voice_id,
        voice_is_cloned=options.voice_is_cloned,
        language=options.language,
        review_storyboard=options.review_storyboard,
        music_track_id=options.music_track_id,
        subtitles=options.subtitles,
        burn_in_subtitles=options.burn_in_subtitles,
        revision=RevisionView(instructions=revision.instructions, scene_ids=list(revision.scene_ids))
        if revision is not None
        else None,
        source_ids=list(options.source_ids),
        web_search=options.web_search,
        pinned_skill_ids=list(options.pinned_skill_ids),
        show_sources_card=options.show_sources_card,
        preview=options.preview,
        custom_render=CustomRenderView(auto_repair=options.custom_render.auto_repair)
        if options.custom_render is not None
        else None,
        video_type=options.video_type,
        format_fields=options.format_fields,
        brand_profile_id=options.brand_profile_id,
        media=options.media,
        generated_images_reserved=options.generated_images_reserved,
    )


def disclosure_of(job: Job) -> AiDisclosure | None:
    if job.ai_disclosure is not None:
        return AiDisclosure(job.ai_disclosure)
    if job.status == JobStatus.COMPLETED.value:
        return AiDisclosure.AI_ASSISTED
    return None


def hold_of(job: Job, hold_hours: int | None) -> JobHoldView | None:
    if job.status != JobStatus.HELD.value:
        return None
    expires_at = job.updated_at + timedelta(hours=hold_hours) if hold_hours is not None else None
    return JobHoldView(reason=HOLD_REASON, held_at=job.updated_at, expires_at=expires_at)


def job_view(job: Job, fallback_scene_ids: Sequence[str] = (), *, hold_hours: int | None = None) -> JobView:
    description = describe_error(job.error_code, job.error_message)
    options = JobOptions.model_validate(job.options)
    return JobView(
        id=job.id,
        source=job_source(job.source),
        topic_id=job.topic_id,
        query=job.query,
        options=options_view(options),
        status=JobStatus(job.status),
        current_stage=job.current_stage,
        credits_estimated=job.credits_estimated,
        credits_reserved=job.credits_reserved,
        credits_charged=job.credits_charged,
        error_code=job.error_code,
        error_title=description.title if description else None,
        error_message=description.message if description else None,
        cancel_requested_at=job.cancel_requested_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
        render_id=job.render_id,
        parent_job_id=job.parent_job_id,
        fallback_scene_ids=list(fallback_scene_ids),
        video_type=options.video_type,
        brand_profile_id=job.brand_profile_id,
        ai_disclosure=disclosure_of(job),
        hold=hold_of(job, hold_hours),
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


@dataclass(frozen=True, slots=True)
class FormatExpectation:
    spec: FormatSpec | None = None
    claim_inputs: ClaimInputs | None = None
    media_cap: int | None = None


def expectation_for(
    options: JobOptions,
    citation_ids: Collection[UUID] | None = None,
    expected_format: FormatExpectation | None = None,
) -> StoryboardExpectation:
    shaped = expected_format or FormatExpectation()
    return StoryboardExpectation(
        duration_ms=options.target_duration_ms,
        aspects=options.aspects,
        language=options.language,
        style=options.style,
        citation_ids=citation_ids,
        video_type=options.video_type if shaped.spec is not None else None,
        format_spec=shaped.spec,
        format_fields=options.format_fields,
        claim_inputs=shaped.claim_inputs,
        media_limits=MediaLimits(shaped.media_cap) if shaped.media_cap is not None else None,
    )


def storyboard_issues(
    storyboard: AnyStoryboard,
    options: JobOptions,
    limits: StoryboardLimits,
    citation_ids: Collection[UUID] | None = None,
    expected_format: FormatExpectation | None = None,
) -> list[StoryboardIssue]:
    return validate_any_storyboard(storyboard, expectation_for(options, citation_ids, expected_format), limits)


def claims_of(storyboard: AnyStoryboard | None) -> list[Claim]:
    return list(storyboard.claims) if isinstance(storyboard, StoryboardV3) else []


def limits_view(limits: StoryboardLimits) -> StoryboardLimitsView:
    return StoryboardLimitsView(
        min_scenes=limits.min_scenes,
        max_scenes=limits.max_scenes,
        duration_tolerance_percent=limits.duration_tolerance_percent,
        min_words_per_second=limits.min_words_per_second,
        max_words_per_second=limits.max_words_per_second,
        nominal_words_per_second=limits.nominal_words_per_second,
        on_screen_text=[
            OnScreenLimitView(aspect=aspect, characters=characters)
            for aspect, characters in limits.on_screen_text_chars.items()
        ],
    )


def storyboard_view(
    row: StoryboardRow,
    options: JobOptions,
    limits: StoryboardLimits,
    expected_format: FormatExpectation | None = None,
) -> StoryboardView:
    content = read_storyboard(row.content)
    return StoryboardView(
        version=row.version,
        approved=row.approved_at is not None,
        origin=row.origin,
        content=content,
        issues=storyboard_issues(content, options, limits, expected_format=expected_format),
        limits=limits_view(limits),
        updated_at=row.updated_at,
    )


def issue_errors(storyboard: AnyStoryboard, issues: Sequence[StoryboardIssue]) -> list[FieldError]:
    positions = {scene.id: scene.position for scene in storyboard.scenes}
    errors: list[FieldError] = []
    for issue in issues:
        position = positions.get(issue.scene_id) if issue.scene_id is not None else None
        field = f"{CONTENT_FIELD}.scenes.{position}" if position is not None else CONTENT_FIELD
        errors.append(FieldError(field=field, message=issue.message, type=issue.code.value))
    return errors


def feedback_view(row: JobFeedback) -> FeedbackView:
    return FeedbackView(
        rating=row.rating,
        tags=list(row.tags),
        comment=row.comment,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def excerpt_of(content: str) -> str:
    return " ".join(content.split())[:EXCERPT_CHARS]


def scene_citations(storyboard: AnyStoryboard | None, resolved: Mapping[UUID, CitationRow]) -> list[SceneCitationsView]:
    if storyboard is None:
        return []
    scenes: list[SceneCitationsView] = []
    for scene in storyboard.scenes:
        items = [
            CitationView(
                chunk_id=row.chunk_id,
                source_title=row.source_title,
                source_uri=row.source_uri,
                heading=row.heading,
                excerpt=excerpt_of(row.content),
            )
            for row in (resolved.get(chunk_id) for chunk_id in scene.citations)
            if row is not None
        ]
        if items:
            scenes.append(SceneCitationsView(scene_id=scene.id, citations=items))
    return scenes


@dataclass(frozen=True, slots=True)
class JobContext:
    memories: Sequence[UsedMemoryRow]
    sources: Sequence[UsedSourceRow]
    skills: Sequence[UsedSkillRow]
    citations: Sequence[SceneCitationsView]
    searched: bool
    feedback: FeedbackView | None
    validation: JobValidationView | None = None
    claims: Sequence[Claim] = ()
    media: JobMediaSummaryView | None = None


def stored_issue(entry: object) -> ValidationIssueView | None:
    try:
        return ValidationIssueView.model_validate(entry)
    except ValidationError:
        return None


def validation_view(job: Job) -> JobValidationView | None:
    if JobOptions.model_validate(job.options).custom_render is None:
        return None
    stored = job.reports.get(VALIDATION_REPORT)
    if not isinstance(stored, Mapping):
        return None
    report = cast("Mapping[str, object]", stored)
    listed = report.get("issues")
    entries = cast("list[object]", listed) if isinstance(listed, list) else []
    issues = [issue for issue in (stored_issue(entry) for entry in entries[:MAX_REPORTED_ISSUES]) if issue is not None]
    errors = sum(1 for issue in issues if issue.severity == "error")
    return JobValidationView(
        valid=report.get("valid") is True,
        errors=errors,
        warnings=len(issues) - errors,
        issues=issues,
    )


def detail_view(view: JobView, context: JobContext) -> JobDetailView:
    web_pages = sum(1 for source in context.sources if source.kind == "web")
    return JobDetailView(
        **dict(view),
        used_memories=[UsedMemoryView(id=row.id, kind=row.kind, content=row.content) for row in context.memories],
        used_sources=[
            UsedSourceView(title=row.title, uri=row.uri, kind=source_kind(row.kind), source_id=row.source_id)
            for row in context.sources
        ],
        used_skills=[
            UsedSkillView(
                name=row.name,
                slug=row.slug,
                version=row.version,
                layer=row.layer,
                selection=selection_of(row.selection),
                is_user=row.is_user,
            )
            for row in context.skills
        ],
        citations=list(context.citations),
        web_search=WebSearchSummaryView(mode=view.options.web_search, searched=context.searched, pages=web_pages),
        feedback=context.feedback,
        validation_report=context.validation,
        claims=list(context.claims),
        media_summary=context.media,
    )


def source_kind(value: str) -> Literal["url", "document", "web"]:
    if value == "web":
        return "web"
    return "url" if value == "url" else "document"


def selection_of(value: str) -> Literal["pinned", "routed"]:
    return "pinned" if value == "pinned" else "routed"
