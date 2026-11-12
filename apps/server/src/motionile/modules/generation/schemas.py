from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.engine.ai.formats import FormatFields
from motionile.engine.ai.job_options import (
    MAX_ASPECTS,
    MAX_DURATION_SECONDS,
    MAX_PINNED_SKILLS,
    MAX_SOURCES,
    MIN_DURATION_SECONDS,
    AspectName,
    JobStatus,
    LanguageCode,
    MediaOption,
    SceneIdentifier,
    Slug,
    WebSearchMode,
)
from motionile.engine.ai.ports import JobSource
from motionile.engine.ai.storyboard import Storyboard, StoryboardIssue
from motionile.engine.ai.storyboard_v3 import Claim, MediaRole, StoryboardV3
from motionile.engine.provenance import AiDisclosure

MAX_QUERY_CHARS = 2_000
MAX_SCENE_SELECTION = 12

type UserQuery = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY_CHARS)]
type Instructions = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUERY_CHARS)]
type AspectChoice = Annotated[list[AspectName], Field(min_length=1, max_length=MAX_ASPECTS)]
type Duration = Annotated[int, Field(ge=MIN_DURATION_SECONDS, le=MAX_DURATION_SECONDS)]
type SourceIdList = Annotated[list[UUID], Field(max_length=MAX_SOURCES)]
type PinnedIdList = Annotated[list[UUID], Field(max_length=MAX_PINNED_SKILLS)]
type StoryboardVersion = Annotated[int, Field(ge=1, le=1_000_000)]


def require_unique_aspects(aspects: list[AspectName] | None) -> None:
    if aspects is not None and len(set(aspects)) != len(aspects):
        raise ValueError("aspects must be unique")


def require_unique_ids(values: list[UUID] | None, name: str) -> None:
    if values is not None and len(set(values)) != len(values):
        raise ValueError(f"{name} must be unique")


def require_brand_choice(use_brand: bool, brand_profile_id: UUID | None) -> None:
    if not use_brand and brand_profile_id is not None:
        raise ValueError("brandProfileId requires useBrand")


def require_captions_for_burn_in(subtitles: bool | None, burn_in_subtitles: bool | None) -> None:
    if burn_in_subtitles and subtitles is False:
        raise ValueError("burnInSubtitles requires subtitles")


class JobOptionsRequest(StrictModel):
    duration_seconds: Duration
    aspects: AspectChoice | None = None
    style: Slug | None = None
    voice_id: UUID | None = None
    language: LanguageCode | None = None
    review_storyboard: bool = False
    music_track_id: UUID | None = None
    subtitles: bool | None = None
    burn_in_subtitles: bool = False
    source_ids: SourceIdList = Field(default_factory=list[UUID])
    web_search: WebSearchMode | None = None
    pinned_skill_ids: PinnedIdList = Field(default_factory=list[UUID])
    show_sources_card: bool = False
    video_type: Slug | None = None
    format_fields: FormatFields | None = None
    brand_profile_id: UUID | None = None
    use_brand: bool = True
    media: MediaOption = "auto"

    @model_validator(mode="after")
    def check_choices(self) -> Self:
        require_unique_aspects(self.aspects)
        require_captions_for_burn_in(self.subtitles, self.burn_in_subtitles)
        require_unique_ids(self.source_ids, "sourceIds")
        require_unique_ids(self.pinned_skill_ids, "pinnedSkillIds")
        require_brand_choice(self.use_brand, self.brand_profile_id)
        return self


class JobOptionsOverrides(StrictModel):
    duration_seconds: Duration | None = None
    aspects: AspectChoice | None = None
    style: Slug | None = None
    voice_id: UUID | None = None
    language: LanguageCode | None = None
    review_storyboard: bool | None = None
    music_track_id: UUID | None = None
    subtitles: bool | None = None
    burn_in_subtitles: bool | None = None
    source_ids: SourceIdList | None = None
    web_search: WebSearchMode | None = None
    pinned_skill_ids: PinnedIdList | None = None
    show_sources_card: bool | None = None
    media: MediaOption | None = None

    @model_validator(mode="after")
    def check_choices(self) -> Self:
        require_unique_aspects(self.aspects)
        require_captions_for_burn_in(self.subtitles, self.burn_in_subtitles)
        require_unique_ids(self.source_ids, "sourceIds")
        require_unique_ids(self.pinned_skill_ids, "pinnedSkillIds")
        return self


class EstimateRequest(StrictModel):
    options: JobOptionsRequest


class ChargingParametersView(ResponseModel):
    base_credits: int
    credits_per_second: int
    extra_aspect_percent: int
    cloned_voice_premium: int
    web_search_credits: int
    preview_credits: int
    generated_image_credits: int
    library_weight_percent: int


class EstimateView(ResponseModel):
    credits: int
    available_credits: int
    affordable: bool
    seconds: int
    aspect_count: int
    cloned_voice: bool
    web_search: WebSearchMode
    web_search_credits: int
    preview: bool
    preview_credits: int
    video_type: str
    media: MediaOption
    media_credits: int
    generated_images_reserved: int
    brand_profile_id: UUID | None
    parameters: ChargingParametersView


class JobCreateRequest(StrictModel):
    topic_id: UUID | None = None
    query: UserQuery | None = None
    options: JobOptionsRequest

    @model_validator(mode="after")
    def exactly_one_source(self) -> Self:
        if (self.topic_id is None) == (self.query is None):
            raise ValueError("send exactly one of topicId or query")
        return self


class SkillTryRequest(StrictModel):
    topic_id: UUID | None = None
    query: UserQuery | None = None
    voice_id: UUID | None = None

    @model_validator(mode="after")
    def exactly_one_source(self) -> Self:
        if (self.topic_id is None) == (self.query is None):
            raise ValueError("send exactly one of topicId or query")
        return self


class RegenerateRequest(StrictModel):
    instructions: Instructions


class ReviseRequest(StrictModel):
    instructions: Instructions
    scene_ids: Annotated[list[SceneIdentifier], Field(max_length=MAX_SCENE_SELECTION)] = Field(default_factory=list)
    options: JobOptionsOverrides | None = None

    @model_validator(mode="after")
    def scenes_are_unique(self) -> Self:
        if len(set(self.scene_ids)) != len(self.scene_ids):
            raise ValueError("sceneIds must be unique")
        return self


class ApproveRequest(StrictModel):
    expected_version: StoryboardVersion


class StoryboardUpdateRequest(StrictModel):
    expected_version: StoryboardVersion
    content: Storyboard | StoryboardV3


class RevisionView(ResponseModel):
    instructions: str
    scene_ids: list[str]


class CustomRenderView(ResponseModel):
    auto_repair: bool


class JobOptionsView(ResponseModel):
    duration_seconds: int
    aspects: list[AspectName]
    style: str
    voice_id: UUID
    voice_is_cloned: bool
    language: str
    review_storyboard: bool
    music_track_id: UUID | None
    subtitles: bool
    burn_in_subtitles: bool
    revision: RevisionView | None
    source_ids: list[UUID]
    web_search: WebSearchMode | None
    pinned_skill_ids: list[UUID]
    show_sources_card: bool
    preview: bool
    custom_render: CustomRenderView | None = None
    video_type: str
    format_fields: FormatFields | None = None
    brand_profile_id: UUID | None = None
    media: MediaOption
    generated_images_reserved: int


class JobHoldView(ResponseModel):
    reason: Literal["safety_review"]
    held_at: datetime
    expires_at: datetime | None


class JobView(ResponseModel):
    id: UUID
    source: JobSource
    topic_id: UUID | None
    query: str
    options: JobOptionsView
    status: JobStatus
    current_stage: str | None
    credits_estimated: int
    credits_reserved: int
    credits_charged: int | None
    error_code: str | None
    error_title: str | None
    error_message: str | None
    cancel_requested_at: datetime | None
    started_at: datetime | None
    completed_at: datetime | None
    render_id: UUID | None
    parent_job_id: UUID | None
    fallback_scene_ids: list[str]
    video_type: str
    brand_profile_id: UUID | None
    ai_disclosure: AiDisclosure | None
    hold: JobHoldView | None
    created_at: datetime
    updated_at: datetime


class UsedMemoryView(ResponseModel):
    id: UUID
    kind: str
    content: str


class UsedSourceView(ResponseModel):
    title: str
    uri: str | None
    kind: Literal["url", "document", "web"]
    source_id: UUID | None


class UsedSkillView(ResponseModel):
    name: str
    slug: str
    version: int
    layer: str
    selection: Literal["pinned", "routed"]
    is_user: bool


class CitationView(ResponseModel):
    chunk_id: UUID
    source_title: str
    source_uri: str | None
    heading: str | None
    excerpt: str


class SceneCitationsView(ResponseModel):
    scene_id: str
    citations: list[CitationView]


class WebSearchSummaryView(ResponseModel):
    mode: WebSearchMode | None
    searched: bool
    pages: int


class FeedbackView(ResponseModel):
    rating: int
    tags: list[str]
    comment: str | None
    created_at: datetime
    updated_at: datetime


class ValidationIssueView(ResponseModel):
    code: str
    severity: Literal["error", "warning"]
    kind: str
    message: str
    scene_id: str | None = None
    aspect: str | None = None
    time_ms: int | None = None


class JobValidationView(ResponseModel):
    valid: bool
    errors: int
    warnings: int
    issues: list[ValidationIssueView]


class MediaRequestSummaryView(ResponseModel):
    scene_id: str
    request_id: str
    role: MediaRole
    status: Literal["pending", "ready", "fallback", "removed"]
    source: Literal["generated", "stock", "user_upload"] | None
    failure_code: str | None


class JobMediaSummaryView(ResponseModel):
    option: MediaOption
    generated_images_reserved: int
    requested: int
    ready: int
    fallback: int
    generated: int
    stock: int
    uploaded: int
    items: list[MediaRequestSummaryView]


class JobDetailView(JobView):
    used_memories: list[UsedMemoryView]
    used_sources: list[UsedSourceView]
    used_skills: list[UsedSkillView]
    citations: list[SceneCitationsView]
    web_search: WebSearchSummaryView
    feedback: FeedbackView | None
    validation_report: JobValidationView | None = None
    claims: list[Claim] = Field(default_factory=list[Claim])
    media_summary: JobMediaSummaryView | None = None


class JobPage(CursorPage[JobView]):
    pass


class JobListQuery(PageQuery):
    status: JobStatus | None = None
    source: JobSource | None = None
    topic_id: UUID | None = None


class OnScreenLimitView(ResponseModel):
    aspect: AspectName
    characters: int


class StoryboardLimitsView(ResponseModel):
    min_scenes: int
    max_scenes: int
    duration_tolerance_percent: int
    min_words_per_second: float
    max_words_per_second: float
    nominal_words_per_second: float
    on_screen_text: list[OnScreenLimitView]


class StoryboardView(ResponseModel):
    version: int
    approved: bool
    origin: str
    content: Storyboard | StoryboardV3
    issues: list[StoryboardIssue]
    limits: StoryboardLimitsView
    updated_at: datetime
