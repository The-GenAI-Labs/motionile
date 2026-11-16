from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, JsonValue, model_validator

from motionile.core.schemas import ResponseModel, StrictModel
from motionile.engine.ai.job_options import AspectName, WebSearchMode
from motionile.engine.ai.scenes.versions import SubmittedSceneModule
from motionile.engine.ai.storyboard import MAX_SCENES, Storyboard
from motionile.modules.generation.schemas import (
    AspectChoice,
    ChargingParametersView,
    Duration,
    JobOptionsOverrides,
    JobOptionsRequest,
    SourceIdList,
    StoryboardLimitsView,
    ValidationIssueView,
    require_captions_for_burn_in,
    require_unique_aspects,
    require_unique_ids,
)

type SceneModules = Annotated[list[SubmittedSceneModule], Field(min_length=1, max_length=MAX_SCENES)]
type SandboxOutcome = Literal["passed", "failed", "not_run", "timed_out", "unavailable"]
type QuoteKind = Literal["create", "custom", "revise"]
type CustomWebSearch = Literal["off", "on"]
STYLE_SKILL_ID_DESCRIPTION = (
    "One of your own enabled style skills (from list_skills); the storyboard's styleSkill must be its slug"
)


class StoryboardValidationRequest(StrictModel):
    storyboard: Storyboard
    source_ids: SourceIdList = Field(default_factory=list[UUID])
    style_skill_id: UUID | None = Field(default=None, description=STYLE_SKILL_ID_DESCRIPTION)

    @model_validator(mode="after")
    def sources_are_unique(self) -> Self:
        require_unique_ids(self.source_ids, "sourceIds")
        return self


class SceneValidationRequest(StrictModel):
    storyboard: Storyboard
    scenes: SceneModules
    aspect: AspectName | None = None
    style_skill_id: UUID | None = Field(default=None, description=STYLE_SKILL_ID_DESCRIPTION)


class CustomRenderOptions(StrictModel):
    voice_id: UUID | None = None
    music_track_id: UUID | None = None
    subtitles: bool | None = None
    burn_in_subtitles: bool = False
    source_ids: SourceIdList = Field(default_factory=list[UUID])
    auto_repair: bool = False
    style_skill_id: UUID | None = Field(default=None, description=STYLE_SKILL_ID_DESCRIPTION)
    web_search: CustomWebSearch = Field(
        default="off",
        description=(
            "on searches the web for the storyboard title, records the pages and lists them on the sources card"
        ),
    )
    show_sources_card: bool = Field(
        default=False, description="Close with a sources card built by code when the storyboard cites a source"
    )

    @model_validator(mode="after")
    def check_choices(self) -> Self:
        require_captions_for_burn_in(self.subtitles, self.burn_in_subtitles)
        require_unique_ids(self.source_ids, "sourceIds")
        return self


class CustomRenderRequest(StrictModel):
    storyboard: Storyboard
    scenes: SceneModules
    options: CustomRenderOptions = Field(default_factory=CustomRenderOptions)


class CreateQuoteRequest(StrictModel):
    kind: Literal["create"]
    options: JobOptionsRequest


class CustomQuoteOptions(StrictModel):
    duration_seconds: Duration
    aspects: AspectChoice
    voice_id: UUID | None = None
    auto_repair: bool = False
    web_search: CustomWebSearch = "off"

    @model_validator(mode="after")
    def aspects_are_unique(self) -> Self:
        require_unique_aspects(self.aspects)
        return self


class CustomQuoteRequest(StrictModel):
    kind: Literal["custom"]
    options: CustomQuoteOptions
    scenes: Annotated[list[SubmittedSceneModule], Field(max_length=MAX_SCENES)] = Field(
        default_factory=list[SubmittedSceneModule],
        description=(
            "The scene modules the render will submit; their registry libraries and components are priced "
            "with the library surcharge, exactly as the render reserves"
        ),
    )


class ReviseQuoteRequest(StrictModel):
    kind: Literal["revise"]
    parent_job_id: UUID
    options: JobOptionsOverrides | None = None


type QuoteRequest = Annotated[CreateQuoteRequest | CustomQuoteRequest | ReviseQuoteRequest, Field(discriminator="kind")]


class ReportEntryView(ResponseModel):
    path: str
    code: str
    message: str


class SceneEstimateView(ResponseModel):
    scene_id: str
    words: int
    target_seconds: float
    estimated_seconds: float
    words_per_second: float


class StoryboardValidationReport(ResponseModel):
    valid: bool
    errors: list[ReportEntryView]
    warnings: list[ReportEntryView]
    target_duration_seconds: float
    estimated_duration_seconds: float
    scenes: list[SceneEstimateView]
    limits: StoryboardLimitsView


class SceneCheckView(ResponseModel):
    scene_id: str
    valid: bool
    issues: list[ValidationIssueView]


class SandboxSummaryView(ResponseModel):
    checked: bool
    outcome: SandboxOutcome
    aspect: AspectName
    errors: int
    warnings: int
    retry_after_seconds: int | None = None


class SceneValidationReport(ResponseModel):
    valid: bool
    sandbox_checked: bool
    narration_timing: Literal["estimated"] = "estimated"
    errors: list[ReportEntryView]
    scenes: list[SceneCheckView]
    document_issues: list[ValidationIssueView]
    sandbox: SandboxSummaryView


class CustomChargingParametersView(ResponseModel):
    base_credits: int
    credits_per_second: int
    repair_percent: int
    extra_aspect_percent: int
    cloned_voice_premium: int
    library_weight_percent: int


class QuoteView(ResponseModel):
    kind: QuoteKind
    formula: Literal["standard", "custom"]
    credits: int
    available_credits: int
    affordable: bool
    seconds: int
    aspect_count: int
    cloned_voice: bool
    web_search: WebSearchMode
    web_search_credits: int
    auto_repair: bool
    repair_credits: int
    parameters: ChargingParametersView
    custom_parameters: CustomChargingParametersView | None = None


class AuthoringGuideView(ResponseModel):
    runtime_version: str
    runtime_contract: str
    guide: str
    storyboard_schema: dict[str, JsonValue]
    scene_module_schema: dict[str, JsonValue]
    runtime_one_two_contract: str
    scene_module_v2_schema: dict[str, JsonValue]
    library_registry: dict[str, JsonValue]
    component_catalog: dict[str, JsonValue]
    library_selection: str
