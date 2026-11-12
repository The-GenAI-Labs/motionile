from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.errors import PipelineErrorCode, pipeline_error
from motionile.engine.ai.graphs.events import EventType, FallbackReason, emit
from motionile.engine.ai.graphs.issues import module_issues, static_records
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import IssueRecord, PipelineState
from motionile.engine.ai.llm.models import LlmCall, LlmTask
from motionile.engine.ai.nodes.blocks import (
    LibraryBrief,
    SceneBrief,
    issues_block,
    module_block,
    module_text,
    narration_block,
    narration_scene_of,
    scene_brief,
    scene_context,
)
from motionile.engine.ai.nodes.calls import (
    REPAIR_KEY,
    SCENE_KEY,
    code_system_blocks,
    load_selected,
    scene_metadata,
    user_skill_blocks,
)
from motionile.engine.ai.nodes.common import call_context
from motionile.engine.ai.nodes.media import JobMedia, job_media
from motionile.engine.ai.ports import (
    CompositionIssue,
    JobSnapshot,
    LoadedSkill,
    RuntimeAssetEntry,
    SceneAttemptKind,
    SceneRecord,
    SelectedSkills,
)
from motionile.engine.ai.prompts.canary import OutputScanner
from motionile.engine.ai.prompts.delimit import DataBoundary
from motionile.engine.ai.scenes.fallback import fallback_module
from motionile.engine.ai.scenes.literals import scene_literals
from motionile.engine.ai.scenes.models import ComposableModule, SceneModule, SceneModuleV2
from motionile.engine.ai.scenes.sources_card import CardSource, sources_card_module
from motionile.engine.ai.storyboard import StoryboardScene
from motionile.engine.ai.storyboards import AnyStoryboard
from motionile.engine.audio.narration_models import NarrationDocument, NarrationScene

SCANNED_SOURCE = "scene_module"
IMMEDIATE_REASK_ATTEMPT = 1


@dataclass(frozen=True, slots=True)
class SceneWork:
    deps: PipelineDependencies
    job: JobSnapshot
    storyboard: AnyStoryboard
    narration: NarrationDocument
    skills: SelectedSkills
    scanner: OutputScanner
    media: JobMedia = field(default_factory=JobMedia)
    runtime_assets: tuple[RuntimeAssetEntry, ...] | None = None

    @property
    def runtime_one_two(self) -> bool:
        return self.deps.config.runtime_one_two

    @property
    def runtime_asset_slugs(self) -> frozenset[str] | None:
        if self.runtime_assets is None:
            return None
        return frozenset(entry.slug for entry in self.runtime_assets)

    @property
    def library_brief(self) -> LibraryBrief | None:
        if not self.runtime_one_two:
            return None
        return LibraryBrief(budgets=self.deps.config.budgets, runtime_assets=self.runtime_assets or ())

    def scene(self, scene_id: str) -> StoryboardScene:
        return next(scene for scene in self.storyboard.scenes if scene.id == scene_id)

    def narration_scene(self, scene_id: str) -> NarrationScene:
        return narration_scene_of(self.narration, scene_id)

    def brief(self, scene: StoryboardScene) -> SceneBrief:
        brief = scene_brief(
            self.storyboard,
            self.narration,
            scene,
            assets=self.media.assets_by_scene.get(scene.id, ()),
            runtime_one_one=self.media.runtime_one_one,
        )
        return replace(brief, library=self.library_brief)

    @property
    def available_assets(self) -> Mapping[str, Collection[str]]:
        return {
            scene_id: frozenset(str(asset.asset_id) for asset in assets)
            for scene_id, assets in self.media.assets_by_scene.items()
        }

    def issues_of(self, module: ComposableModule) -> list[CompositionIssue]:
        return module_issues(
            module,
            self.available_assets.get(module.scene_id, ()),
            budgets=self.deps.config.budgets,
            runtime_assets=self.runtime_asset_slugs,
        )

    def static_records_of(self, records: Sequence[SceneRecord]) -> list[IssueRecord]:
        return static_records(
            records, self.available_assets, budgets=self.deps.config.budgets, runtime_assets=self.runtime_asset_slugs
        )

    def skills_for(self, scene: StoryboardScene) -> list[LoadedSkill]:
        named = [
            skill
            for skill in self.skills.visual
            if skill.summary.slug in scene.visual_skills or self.skills.is_pinned(skill)
        ]
        return [self.skills.style, *self.skills.domain, *(named or self.skills.visual)]


async def load_scene_work(deps: PipelineDependencies, state: PipelineState, job_id: UUID) -> SceneWork:
    job = await deps.store.snapshot(job_id)
    approved = await deps.store.approved_storyboard(job_id)
    narration = await deps.store.narration(job_id)
    if approved is None or narration is None:
        raise pipeline_error(PipelineErrorCode.COMPOSITION_INVALID)
    skills = await load_selected(deps, state, job.user_id)
    scanner = deps.scanner_factory(await deps.prompts.all_active(), ())
    media = await job_media(deps, state, job)
    return SceneWork(deps, job, approved.content, narration, skills, scanner, media, await runtime_assets_of(deps))


async def runtime_assets_of(deps: PipelineDependencies) -> tuple[RuntimeAssetEntry, ...] | None:
    if not deps.config.runtime_one_two or deps.runtime_assets is None:
        return None
    return tuple(await deps.runtime_assets.enabled())


async def enabled_runtime_asset_slugs(deps: PipelineDependencies) -> frozenset[str] | None:
    if deps.runtime_assets is None:
        return None
    return frozenset(entry.slug for entry in await deps.runtime_assets.enabled())


async def ask_module(  # noqa: PLR0913
    work: SceneWork,
    scene: StoryboardScene,
    *,
    stage: Stage,
    task: LlmTask,
    key: str,
    attempt: int | None = None,
    previous: ComposableModule | None = None,
    issues: Sequence[CompositionIssue] = (),
) -> ComposableModule:
    skills = work.skills_for(scene)
    boundary = DataBoundary.new()
    blocks = [
        *user_skill_blocks(skills, boundary),
        scene_context(work.brief(scene), boundary, attempt),
        narration_block(work.narration_scene(scene.id), boundary),
    ]
    if previous is not None:
        blocks.extend([module_block(previous, boundary), issues_block(issues, boundary)])
    call = LlmCall(
        task=task,
        context=call_context(work.job, stage, key),
        system_blocks=await code_system_blocks(
            work.deps,
            SCENE_KEY if task is LlmTask.SCENE else REPAIR_KEY,
            skills,
            runtime_one_two=work.runtime_one_two,
        ),
        user_blocks=blocks,
        metadata=scene_metadata(scene.id),
    )
    produced: ComposableModule
    if work.runtime_one_two:
        produced = (await work.deps.llm.generate(call, SceneModuleV2)).output
    else:
        produced = (await work.deps.llm.generate(call, SceneModule)).output
    module = produced.model_copy(update={"scene_id": scene.id})
    work.scanner.ensure_clean_scene(module_text(module), scene_literals(module), source=SCANNED_SOURCE)
    return module


async def produce_module(work: SceneWork, scene: StoryboardScene) -> ComposableModule:
    module = await ask_module(work, scene, stage=Stage.SCENES, task=LlmTask.SCENE, key=f"scene:{scene.id}")
    findings = work.issues_of(module)
    if not findings:
        return module
    return await ask_module(
        work,
        scene,
        stage=Stage.SCENES,
        task=LlmTask.REPAIR,
        key=f"scene:{scene.id}:reask",
        attempt=IMMEDIATE_REASK_ATTEMPT,
        previous=module,
        issues=findings,
    )


async def sources_card_for(work: SceneWork) -> SceneModule | None:
    retriever = work.deps.retriever
    cited = work.storyboard.cited_chunk_ids
    if retriever is None or not cited:
        return None
    order = {chunk_id: position for position, chunk_id in enumerate(cited)}
    passages = await retriever.passages_by_ids(work.job, cited)
    ordered = sorted(passages.items, key=lambda passage: order.get(passage.chunk_id, len(order)))
    sources = [CardSource(passage.source_title, passage.source_uri) for passage in ordered]
    return sources_card_module(work.storyboard.language, sources) if sources else None


async def store_fallback(work: SceneWork, scene_id: str, reason: FallbackReason, stage: Stage) -> None:
    await work.deps.store.save_scene_module(work.job.id, fallback_module(scene_id), SceneAttemptKind.FALLBACK, [])
    await emit(work.deps, work.job.id, EventType.SCENE_FALLBACK, stage, {"sceneId": scene_id, "reason": reason.value})
