import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from motionile.engine.ai.guardrails.input_guard import InputGuard
from motionile.engine.ai.guardrails.output_guard import OutputGuard
from motionile.engine.ai.job_options import MAX_DURATION_SECONDS
from motionile.engine.ai.llm.models import LlmClient
from motionile.engine.ai.media_ports import SceneMediaPort
from motionile.engine.ai.ports import (
    ActivePrompt,
    BrandLookup,
    CompositionChecker,
    ContextProvider,
    LoadedSkill,
    Narrator,
    PipelineStore,
    PromptStore,
    RenderGateway,
    RuntimeAssetCatalog,
    SkillCatalog,
    SkillRouter,
)
from motionile.engine.ai.prompts.canary import OutputScanner
from motionile.engine.ai.references.ports import JobContextRecorder, KnowledgeRetriever, MemoryRecall
from motionile.engine.ai.scenes.models import SceneBudgets
from motionile.engine.ai.skills.ports import PinnedSkills, UserSkillCatalog
from motionile.engine.ai.storyboard import StoryboardLimits
from motionile.engine.safety import ContentSafety

type ScannerFactory = Callable[[Sequence[ActivePrompt], Sequence[LoadedSkill]], OutputScanner]

MS_PER_SECOND = 1000
DEFAULT_RENDER_FPS = 30
DEFAULT_MAX_MEDIA_REQUESTS = 8


class Clock(Protocol):
    def monotonic(self) -> float: ...

    def now(self) -> datetime: ...


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def now(self) -> datetime:
        return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class MediaPipelineConfig:
    enabled: bool = True
    max_requests_per_job: int = DEFAULT_MAX_MEDIA_REQUESTS
    render_fps: int = DEFAULT_RENDER_FPS


@dataclass(frozen=True, slots=True)
class PipelineConfig:
    max_repairs: int = 2
    scene_concurrency: int = 4
    skill_token_budget: int = 12_000
    limits: StoryboardLimits = field(default_factory=StoryboardLimits)
    visual_review_enabled: bool = True
    render_poll_seconds: float = 2.0
    render_timeout_seconds: float = 1_800.0
    approval_timeout_hours: int = 168
    max_duration_ms: int = MAX_DURATION_SECONDS * MS_PER_SECOND
    grounding_min_words: int = 12
    max_paraphrase_asks: int = 1
    media: MediaPipelineConfig = field(default_factory=MediaPipelineConfig)
    runtime_one_two: bool = False
    budgets: SceneBudgets = field(default_factory=SceneBudgets)

    @property
    def recursion_limit(self) -> int:
        return 40 + 12 * (self.max_repairs + 1)


@dataclass(frozen=True, slots=True)
class PipelineDependencies:
    store: PipelineStore
    narrator: Narrator
    checker: CompositionChecker
    renders: RenderGateway
    prompts: PromptStore
    skill_router: SkillRouter
    catalog: SkillCatalog
    llm: LlmClient
    input_guard: InputGuard
    output_guard: OutputGuard
    providers: Sequence[ContextProvider] = ()
    user_skills: UserSkillCatalog | None = None
    pinned_skills: PinnedSkills | None = None
    retriever: KnowledgeRetriever | None = None
    memory: MemoryRecall | None = None
    recorder: JobContextRecorder | None = None
    safety: ContentSafety | None = None
    brand: BrandLookup | None = None
    media: SceneMediaPort | None = None
    runtime_assets: RuntimeAssetCatalog | None = None
    config: PipelineConfig = field(default_factory=PipelineConfig)
    clock: Clock = field(default_factory=SystemClock)
    scanner_factory: ScannerFactory = OutputScanner
