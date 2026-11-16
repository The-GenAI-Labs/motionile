from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, Protocol
from uuid import UUID

from pydantic import JsonValue

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.job_options import JobOptions, JobStatus, WebSearchMode
from motionile.engine.ai.llm.models import CallContext
from motionile.engine.ai.scenes.models import ComposableModule
from motionile.engine.ai.storyboards import AnyStoryboard
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.brand import BrandCopyRules, BrandTokens
from motionile.engine.brand.pronunciation import PronunciationPlan
from motionile.engine.media import MediaSource, SceneAssetRef
from motionile.engine.provenance import AiDisclosure

if TYPE_CHECKING:
    from motionile.engine.ai.memory.models import RecalledMemories

type JobSource = Literal["catalog", "query", "mcp"]
type EventPayload = Mapping[str, JsonValue]
type SourceKindName = Literal["url", "document", "web"]
type ContributionKind = Literal["memory", "knowledge", "web"]
type SceneMediaStatus = Literal["pending", "ready", "fallback", "removed"]


class StoryboardOrigin(StrEnum):
    PLANNER = "planner"
    CRITIC = "critic"
    REGENERATION = "regeneration"
    USER = "user"


class SceneAttemptKind(StrEnum):
    INITIAL = "initial"
    REPAIR = "repair"
    FALLBACK = "fallback"


class SkillLayer(StrEnum):
    STYLE = "style"
    VISUAL = "visual"
    DOMAIN = "domain"
    FORMAT = "format"


@dataclass(frozen=True, slots=True)
class TopicContext:
    id: UUID
    title: str
    description: str | None
    category: str
    subcategory: str
    skill_hints: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PreferenceContext:
    style: str | None = None
    pace: str | None = None
    language: str | None = None
    depth: str | None = None
    web_search_default: WebSearchMode = "auto"
    memory_enabled: bool = True


@dataclass(frozen=True, slots=True)
class StoredStoryboard:
    id: UUID
    version: int
    content: AnyStoryboard
    approved: bool


@dataclass(frozen=True, slots=True)
class ParentContext:
    job_id: UUID
    storyboard: AnyStoryboard


@dataclass(frozen=True, slots=True)
class JobSnapshot:
    id: UUID
    user_id: UUID
    source: JobSource
    query: str
    topic: TopicContext | None
    options: JobOptions
    status: JobStatus
    cancel_requested: bool
    preferences: PreferenceContext
    parent: ParentContext | None = None
    render_id: UUID | None = None
    credits_reserved: int = 0


@dataclass(frozen=True, slots=True)
class JobEventDraft:
    type: str
    stage: str | None = None
    payload: EventPayload = field(default_factory=dict[str, JsonValue])
    persist: bool = True


@dataclass(frozen=True, slots=True)
class SceneRecord:
    scene_id: str
    position: int
    module: ComposableModule | None
    attempts: int
    is_fallback: bool


@dataclass(frozen=True, slots=True)
class CompositionIssue:
    code: str
    severity: Literal["error", "warning"]
    kind: str
    message: str
    scene_id: str | None = None
    aspect: str | None = None
    time_ms: int | None = None
    detail: EventPayload = field(default_factory=dict[str, JsonValue])

    @property
    def is_blocking(self) -> bool:
        return self.severity == "error"


@dataclass(frozen=True, slots=True)
class CompositionCheck:
    valid: bool
    issues: tuple[CompositionIssue, ...]
    report: EventPayload = field(default_factory=dict[str, JsonValue])


@dataclass(frozen=True, slots=True)
class SampledFrame:
    scene_id: str
    aspect: str
    time_ms: int
    png: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class NarrationScript:
    scene_id: str
    text: str


@dataclass(frozen=True, slots=True)
class RenderProgress:
    render_id: UUID
    status: str
    stage: str | None
    progress: int
    terminal: bool
    failed: bool
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class ActivePrompt:
    key: str
    version_id: UUID
    version: int
    body: str = field(repr=False)
    canary: str = field(repr=False)
    variables: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SkillSummary:
    slug: str
    name: str
    description: str
    layer: SkillLayer
    version_id: UUID
    token_count: int = 0
    similarity: float | None = None
    skill_id: UUID | None = None
    is_user: bool = False


@dataclass(frozen=True, slots=True)
class LoadedSkill:
    summary: SkillSummary
    body: str = field(repr=False)
    tokens: Mapping[str, str]
    token_count: int


@dataclass(frozen=True, slots=True)
class SelectedSkills:
    style: LoadedSkill
    visual: tuple[LoadedSkill, ...]
    domain: tuple[LoadedSkill, ...]
    reasons: Mapping[str, str]
    pinned: frozenset[str] = frozenset()
    format_skill: LoadedSkill | None = None

    @property
    def all(self) -> tuple[LoadedSkill, ...]:
        formats = () if self.format_skill is None else (self.format_skill,)
        return (self.style, *formats, *self.visual, *self.domain)

    @property
    def system(self) -> tuple[LoadedSkill, ...]:
        return tuple(skill for skill in self.all if not skill.summary.is_user)

    @property
    def user(self) -> tuple[LoadedSkill, ...]:
        return tuple(skill for skill in self.all if skill.summary.is_user)

    def is_pinned(self, skill: LoadedSkill) -> bool:
        return skill.summary.slug in self.pinned


@dataclass(frozen=True, slots=True)
class SourceUse:
    source_id: UUID | None
    kind: SourceKindName
    title: str
    uri: str | None
    position: int


@dataclass(frozen=True, slots=True)
class SkillUse:
    version_id: UUID
    skill_id: UUID | None
    slug: str
    pinned: bool
    user: bool


@dataclass(frozen=True, slots=True)
class ContextContribution:
    kind: ContributionKind
    count: int = 0
    tokens: int = 0
    memory_ids: tuple[UUID, ...] = ()
    chunk_ids: tuple[UUID, ...] = ()
    sources: tuple[SourceUse, ...] = ()
    web_searched: bool = False
    web_decision: str | None = None


@dataclass(frozen=True, slots=True)
class ContextSection:
    title: str
    text: str
    reference: bool = False
    contribution: ContextContribution | None = None
    memories: "RecalledMemories | None" = None


class JobBrand(AiModel):
    profile_id: UUID
    tokens: BrandTokens
    copy_rules: BrandCopyRules
    pronunciation: PronunciationPlan | None = None


@dataclass(frozen=True, slots=True)
class SceneMediaRecord:
    scene_id: str
    request_key: str
    status: SceneMediaStatus
    asset: SceneAssetRef | None = None
    source: MediaSource | None = None
    failure_code: str | None = None
    generated_images: int = 0

    @property
    def ready(self) -> bool:
        return self.status == "ready" and self.asset is not None


@dataclass(frozen=True, slots=True)
class MediaInventory:
    records: tuple[SceneMediaRecord, ...] = ()
    credits: tuple[str, ...] = ()
    photographic_generated_images: int = 0
    generated_clips: int = 0
    generated_images: int = 0


@dataclass(frozen=True, slots=True)
class CompositionMedia:
    brand: BrandTokens | None = None
    assets: tuple[SceneAssetRef, ...] = ()
    credits: tuple[str, ...] = ()
    pronunciation: PronunciationPlan | None = None

    @property
    def empty(self) -> bool:
        return self.brand is None and not self.assets and self.pronunciation is None

    @property
    def needs_runtime_one_one(self) -> bool:
        return self.brand is not None or bool(self.assets)


class PipelineStore(Protocol):
    async def snapshot(self, job_id: UUID) -> JobSnapshot: ...

    async def reservation_active(self, job_id: UUID) -> bool: ...

    async def transition(self, job_id: UUID, to: JobStatus, *, stage: str) -> bool: ...

    async def emit(self, job_id: UUID, event: JobEventDraft) -> None: ...

    async def save_storyboard(
        self, job_id: UUID, storyboard: AnyStoryboard, origin: StoryboardOrigin
    ) -> StoredStoryboard: ...

    async def latest_storyboard(self, job_id: UUID) -> StoredStoryboard | None: ...

    async def approved_storyboard(self, job_id: UUID) -> StoredStoryboard | None: ...

    async def approve_storyboard(self, job_id: UUID, storyboard_id: UUID) -> None: ...

    async def save_narration(self, job_id: UUID, narration: NarrationDocument) -> None: ...

    async def narration(self, job_id: UUID) -> NarrationDocument | None: ...

    async def save_scene_module(
        self,
        job_id: UUID,
        module: ComposableModule,
        kind: SceneAttemptKind,
        issues: Sequence[CompositionIssue],
    ) -> None: ...

    async def scenes(self, job_id: UUID) -> list[SceneRecord]: ...

    async def save_reports(self, job_id: UUID, *, validation: EventPayload, review: EventPayload) -> None: ...

    async def attach_render(self, job_id: UUID, render_id: UUID) -> None: ...

    async def hold(self, job_id: UUID, *, stage: str, review_id: UUID | None) -> bool: ...

    async def fail(self, job_id: UUID, code: str, message: str) -> None: ...

    async def complete(
        self,
        job_id: UUID,
        *,
        final_duration_ms: int,
        disclosure: AiDisclosure | None = None,
        generated_images: int = 0,
    ) -> None: ...

    async def finish_cancellation(self, job_id: UUID) -> None: ...


class Narrator(Protocol):
    async def narrate(
        self,
        job: JobSnapshot,
        scenes: Sequence[NarrationScript],
        *,
        pronunciation: PronunciationPlan | None = None,
    ) -> NarrationDocument: ...


class CompositionChecker(Protocol):
    async def check(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        media: CompositionMedia | None = None,
    ) -> CompositionCheck: ...

    async def sample_frames(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        media: CompositionMedia | None = None,
    ) -> list[SampledFrame]: ...


class RenderGateway(Protocol):
    async def start(
        self,
        job: JobSnapshot,
        html: str,
        scenes: Sequence[NarrationScript],
        *,
        media: CompositionMedia | None = None,
    ) -> UUID: ...

    def follow(self, render_id: UUID) -> AsyncIterator[RenderProgress]: ...

    async def cancel(self, render_id: UUID) -> None: ...


class PromptStore(Protocol):
    async def active(self, key: str) -> ActivePrompt: ...

    async def all_active(self) -> list[ActivePrompt]: ...


class SkillCatalog(Protocol):
    async def nearest(self, layer: SkillLayer, embedding: Sequence[float], limit: int) -> list[SkillSummary]: ...

    async def by_slugs(self, slugs: Sequence[str]) -> list[SkillSummary]: ...

    async def load(self, slugs: Sequence[str]) -> list[LoadedSkill]: ...


class SkillRouter(Protocol):
    async def select(
        self,
        job: JobSnapshot,
        context: CallContext,
        *,
        token_budget: int,
        memories: "RecalledMemories | None" = None,
    ) -> SelectedSkills: ...


class ContextProvider(Protocol):
    @property
    def name(self) -> str: ...

    async def gather(self, job: JobSnapshot) -> ContextSection | None: ...


class BrandLookup(Protocol):
    async def resolve(self, job: JobSnapshot) -> JobBrand | None: ...


@dataclass(frozen=True, slots=True)
class RuntimeAssetEntry:
    slug: str
    kind: str
    tags: tuple[str, ...]
    description: str
    licence: str


class RuntimeAssetCatalog(Protocol):
    async def enabled(self) -> Sequence[RuntimeAssetEntry]: ...
