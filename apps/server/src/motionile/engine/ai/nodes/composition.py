from dataclasses import dataclass, field
from uuid import UUID

from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.errors import PipelineErrorCode, pipeline_error
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.nodes.common import job_id_of, stage_scope
from motionile.engine.ai.nodes.media import JobMedia, job_media
from motionile.engine.ai.nodes.styles import tokens_from_state
from motionile.engine.ai.ports import CompositionMedia, SceneRecord
from motionile.engine.ai.scenes.composer import ComposeError, compose
from motionile.engine.ai.scenes.models import ComposableModule
from motionile.engine.ai.storyboards import AnyStoryboard
from motionile.engine.audio.narration_models import NarrationDocument


@dataclass(frozen=True, slots=True)
class Composition:
    storyboard: AnyStoryboard
    narration: NarrationDocument
    records: tuple[SceneRecord, ...]
    html: str
    media: CompositionMedia = field(default_factory=CompositionMedia)

    @property
    def fallback_ids(self) -> frozenset[str]:
        return frozenset(record.scene_id for record in self.records if record.is_fallback)

    @property
    def media_or_none(self) -> CompositionMedia | None:
        return None if self.media.empty else self.media


def modules_of(records: tuple[SceneRecord, ...]) -> list[ComposableModule]:
    return [record.module for record in records if record.module is not None]


async def load_composition(deps: PipelineDependencies, state: PipelineState, job_id: UUID) -> Composition:
    approved = await deps.store.approved_storyboard(job_id)
    narration = await deps.store.narration(job_id)
    if approved is None or narration is None:
        raise pipeline_error(PipelineErrorCode.COMPOSITION_INVALID)
    tokens = tokens_from_state(state, approved.content.style_skill)
    if tokens is None:
        raise pipeline_error(PipelineErrorCode.NO_STYLE_SKILL)
    records = tuple(sorted(await deps.store.scenes(job_id), key=lambda record: record.position))
    media = await composition_media(deps, state, job_id)
    try:
        html = compose(modules_of(records), approved.content, tokens, brand=media.brand, assets=media.assets)
    except ComposeError:
        raise pipeline_error(PipelineErrorCode.COMPOSITION_INVALID) from None
    return Composition(storyboard=approved.content, narration=narration, records=records, html=html, media=media)


async def composition_media(deps: PipelineDependencies, state: PipelineState, job_id: UUID) -> CompositionMedia:
    if deps.media is None and not state.get("brand"):
        return JobMedia().composition
    job = await deps.store.snapshot(job_id)
    return (await job_media(deps, state, job)).composition


async def run_compose(deps: PipelineDependencies, state: PipelineState) -> PipelineState:
    job_id = job_id_of(state)
    async with stage_scope(deps, job_id, Stage.COMPOSE):
        await load_composition(deps, state, job_id)
    return {}
