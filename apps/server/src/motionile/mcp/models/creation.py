from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from motionile.engine.ai.job_options import MAX_SOURCES, AspectName, SceneIdentifier
from motionile.engine.ai.scenes.versions import SubmittedSceneModule
from motionile.engine.ai.storyboard import MAX_SCENES, Storyboard, StoryboardIssue
from motionile.engine.ai.storyboard_v3 import Claim, StoryboardV3
from motionile.mcp.models.common import UNTRUSTED, IdempotencyKey, MaxCredits, ToolInput, ToolOutput
from motionile.mcp.models.videos import VideoIdInput
from motionile.modules.generation import (
    CustomRenderOptions,
    JobOptionsOverrides,
    JobOptionsRequest,
    ReportEntryView,
    SandboxSummaryView,
    SceneCheckView,
    SceneEstimateView,
    ValidationIssueView,
)

MIN_QUERY_CHARS = 3
MAX_QUERY_CHARS = 2_000
MAX_INSTRUCTION_CHARS = 2_000
MAX_REVISED_SCENES = 12
MAX_STORYBOARD_VERSION = 1_000_000
STYLE_SKILL_ID_HELP = "Your own style skill from list_skills when the storyboard's styleSkill is its slug"

type Query = Annotated[str, StringConstraints(min_length=MIN_QUERY_CHARS, max_length=MAX_QUERY_CHARS), UNTRUSTED]
type Instructions = Annotated[str, StringConstraints(min_length=1, max_length=MAX_INSTRUCTION_CHARS), UNTRUSTED]
type EditableStoryboard = Storyboard | StoryboardV3
type StoryboardVersion = Annotated[
    int,
    Field(ge=1, le=MAX_STORYBOARD_VERSION, description="The version from get_storyboard; edits of an older one fail"),
]
type SceneModules = Annotated[
    list[SubmittedSceneModule],
    Field(
        min_length=1,
        max_length=MAX_SCENES,
        description=(
            "One scene-module@1, or scene-module@2 for registry libraries and components, per storyboard scene, "
            "in any order, matched by sceneId"
        ),
    ),
]
type SourceIds = Annotated[
    list[UUID], Field(max_length=MAX_SOURCES, description="Knowledge source IDs the storyboard may cite")
]


def require_unique(values: list[UUID] | list[str], name: str) -> None:
    if len(set(values)) != len(values):
        raise ValueError(f"{name} must be unique")


class CreateVideoInput(ToolInput):
    topic_id: UUID | None = Field(default=None, description="A catalog topic ID from search_topics or get_topic")
    query: Query | None = Field(default=None, description="The question or topic in the user's words, without a topic")
    options: JobOptionsRequest = Field(
        description=(
            "The same options the web app offers, including videoType (from list_formats), formatFields, "
            "brandProfileId (from list_brand_profiles) and media; pass the same object to estimate first"
        )
    )
    max_credits: MaxCredits
    idempotency_key: IdempotencyKey

    @model_validator(mode="after")
    def exactly_one_subject(self) -> Self:
        if (self.topic_id is None) == (self.query is None):
            raise ValueError("send exactly one of topicId or query")
        return self


class ReviseVideoInput(VideoIdInput):
    instructions: Instructions = Field(description="What to change, in the user's words")
    scene_ids: Annotated[list[SceneIdentifier], Field(max_length=MAX_REVISED_SCENES)] = Field(
        default_factory=list[str], description="Only revise these scenes of the original storyboard; all when empty"
    )
    options: JobOptionsOverrides | None = Field(default=None, description="Options to change from the original video")
    max_credits: MaxCredits
    idempotency_key: IdempotencyKey

    @model_validator(mode="after")
    def scenes_are_unique(self) -> Self:
        require_unique(self.scene_ids, "sceneIds")
        return self


class RenderCustomVideoInput(ToolInput):
    storyboard: Storyboard = Field(
        description="A storyboard@2 document; its duration, aspects, language and style decide the render"
    )
    scenes: SceneModules
    options: CustomRenderOptions = Field(
        default_factory=CustomRenderOptions,
        description=(
            "voiceId, musicTrackId, subtitles, burnInSubtitles, sourceIds, autoRepair, styleSkillId (your own "
            "style skill), webSearch (on adds the web search credits) and showSourcesCard"
        ),
    )
    max_credits: MaxCredits
    idempotency_key: IdempotencyKey


class ValidateStoryboardInput(ToolInput):
    storyboard: Storyboard = Field(description="The storyboard@2 document to check")
    source_ids: SourceIds = Field(default_factory=list[UUID])
    style_skill_id: UUID | None = Field(default=None, description=STYLE_SKILL_ID_HELP)

    @model_validator(mode="after")
    def sources_are_unique(self) -> Self:
        require_unique(self.source_ids, "sourceIds")
        return self


class ValidateScenesInput(ToolInput):
    storyboard: Storyboard = Field(description="The storyboard@2 document the scenes belong to")
    scenes: SceneModules
    aspect: AspectName | None = Field(
        default=None, description="The aspect to check; the storyboard's first if omitted"
    )
    style_skill_id: UUID | None = Field(default=None, description=STYLE_SKILL_ID_HELP)


class GetStoryboardInput(VideoIdInput):
    pass


class UpdateStoryboardInput(VideoIdInput):
    expected_version: StoryboardVersion
    content: EditableStoryboard = Field(
        description=(
            "The whole edited storyboard: narration, visual briefs, order, added or removed scenes, and for "
            "storyboard@3 the claims and each scene's mediaRequests with their selection (auto, stock, none or "
            "regenerate; upload selections only as already chosen in the web app)"
        )
    )


class RegenerateStoryboardInput(VideoIdInput):
    instructions: Instructions = Field(description="How the new storyboard should differ, in the user's words")


class ApproveStoryboardInput(VideoIdInput):
    expected_version: StoryboardVersion


class VideoJob(ToolOutput):
    id: str = Field(description="The video ID; pass it as videoId to get_video")
    title: str
    status: str
    stage: str | None
    terminal: bool
    kind: Literal["motionile_ai", "custom", "revision"]
    review_storyboard: bool
    estimated_credits: int
    reserved_credits: int
    parent_video_id: str | None
    poll_after_seconds: int | None
    next_step: str
    web_url: str
    resource_uri: str


class SceneTiming(ToolOutput):
    scene_id: str
    position: int
    target_seconds: float
    words: int
    media_requests: int = 0


class StoryboardRules(ToolOutput):
    min_scenes: int
    max_scenes: int
    duration_tolerance_percent: int
    min_words_per_second: float
    max_words_per_second: float


class StoryboardDetail(ToolOutput):
    video_id: str
    video_status: str
    version: int
    approved: bool
    editable: bool
    origin: str
    valid: bool
    total_seconds: float
    scenes: list[SceneTiming]
    issues: list[StoryboardIssue]
    limits: StoryboardRules
    video_type: str | None = Field(default=None, description="The video type of a storyboard@3")
    claims: list[Claim] = Field(
        default_factory=list[Claim], description="Every figure, endorsement and quotation with its source"
    )
    content: EditableStoryboard
    updated_at: str
    web_url: str
    resource_uri: str


class StoryboardReport(ToolOutput):
    valid: bool
    errors: list[ReportEntryView]
    warnings: list[ReportEntryView]
    target_duration_seconds: float
    estimated_duration_seconds: float
    scenes: list[SceneEstimateView]
    next_step: str


class ScenesReport(ToolOutput):
    valid: bool
    sandbox_checked: bool
    narration_timing: str
    errors: list[ReportEntryView]
    scenes: list[SceneCheckView]
    document_issues: list[ValidationIssueView]
    sandbox: SandboxSummaryView
    next_step: str
