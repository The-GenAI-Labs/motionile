from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final

from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.events import EventType, emit
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.nodes.common import ensure_active, job_id_of, stage_scope
from motionile.engine.ai.nodes.planning import brand_of
from motionile.engine.ai.ports import CompositionMedia, JobBrand, JobSnapshot, MediaInventory, SceneMediaRecord
from motionile.engine.ai.skills.loader import shipped_format_specs
from motionile.engine.ai.storyboard_v3 import SceneV3, StoryboardV3
from motionile.engine.brand.pronunciation import PronunciationPlan
from motionile.engine.media import SceneAssetRef
from motionile.engine.media.resolve import MediaJob
from motionile.engine.provenance import AiDisclosure, DisclosureInputs
from motionile.engine.provenance.disclosure import compute_disclosure

MAX_CREDIT_LINES: Final = 12
MAX_CREDIT_CHARS: Final = 160
MAX_RENDER_ASSETS: Final = 24
NO_MEDIA_CODE: Final = "none"


def pronunciation_plan(brand: JobBrand | None) -> PronunciationPlan | None:
    if brand is None or brand.pronunciation is None or not brand.pronunciation.entries:
        return None
    return brand.pronunciation


@dataclass(frozen=True, slots=True)
class JobMedia:
    inventory: MediaInventory = field(default_factory=MediaInventory)
    brand: JobBrand | None = None

    @property
    def ready(self) -> tuple[SceneMediaRecord, ...]:
        return tuple(record for record in self.inventory.records if record.ready)

    @property
    def assets(self) -> tuple[SceneAssetRef, ...]:
        unique: dict[str, SceneAssetRef] = {}
        for record in self.ready:
            if record.asset is not None:
                unique.setdefault(str(record.asset.asset_id), record.asset)
        return tuple(unique.values())[:MAX_RENDER_ASSETS]

    @property
    def assets_by_scene(self) -> Mapping[str, tuple[SceneAssetRef, ...]]:
        kept = {str(asset.asset_id) for asset in self.assets}
        grouped: dict[str, list[SceneAssetRef]] = {}
        for record in self.ready:
            if record.asset is not None and str(record.asset.asset_id) in kept:
                grouped.setdefault(record.scene_id, []).append(record.asset)
        return {scene_id: tuple(assets) for scene_id, assets in grouped.items()}

    @property
    def credits(self) -> tuple[str, ...]:
        lines = [line[:MAX_CREDIT_CHARS] for line in self.inventory.credits if line.strip()]
        return tuple(dict.fromkeys(lines))[:MAX_CREDIT_LINES]

    @property
    def composition(self) -> CompositionMedia:
        return CompositionMedia(
            brand=self.brand.tokens if self.brand is not None else None,
            assets=self.assets,
            credits=self.credits,
            pronunciation=pronunciation_plan(self.brand),
        )

    @property
    def runtime_one_one(self) -> bool:
        return self.composition.needs_runtime_one_one


@dataclass(frozen=True, slots=True)
class MediaPlan:
    storyboard: StoryboardV3
    job: JobSnapshot
    brand: JobBrand | None
    render_fps: int

    @property
    def promotional(self) -> bool:
        spec = shipped_format_specs().get(self.storyboard.video_type)
        return spec is not None and spec.promotional

    @property
    def palette(self) -> tuple[str, ...]:
        if self.brand is None:
            return ()
        palette = self.brand.tokens.palette
        return (palette.background, palette.surface, palette.text, palette.accent, palette.secondary)

    @property
    def scenes(self) -> list[SceneV3]:
        return [scene for scene in self.storyboard.scenes if scene.media_requests]

    def media_job(self, scene: SceneV3) -> MediaJob:
        job = self.job
        return MediaJob(
            user_id=job.user_id,
            job_id=job.id,
            scene_id=scene.id,
            scene_duration_ms=scene.target_duration_ms,
            call_key=f"{job.id}:media:{scene.id}",
            option=job.options.media,
            promotional=self.promotional,
            palette=self.palette,
            render_fps=self.render_fps,
            language=self.storyboard.language,
            video_type=self.storyboard.video_type,
            narration=scene.narration,
        )


async def announce(deps: PipelineDependencies, job: JobSnapshot, record: SceneMediaRecord) -> None:
    if record.ready and record.source is not None:
        payload = {"sceneId": record.scene_id, "requestId": record.request_key, "source": record.source.value}
        await emit(deps, job.id, EventType.SCENE_MEDIA_READY, Stage.MEDIA, payload)
        return
    code = record.failure_code or (NO_MEDIA_CODE if record.status == "removed" else None)
    if code is not None:
        payload = {"sceneId": record.scene_id, "requestId": record.request_key, "code": code}
        await emit(deps, job.id, EventType.SCENE_MEDIA_FALLBACK, Stage.MEDIA, payload)


async def run_media(deps: PipelineDependencies, state: PipelineState) -> PipelineState:
    port = deps.media
    if port is None:
        return {}
    job_id = job_id_of(state)
    approved = await deps.store.approved_storyboard(job_id)
    storyboard = approved.content if approved is not None else None
    if not isinstance(storyboard, StoryboardV3) or storyboard.media_request_count == 0:
        return {}
    async with stage_scope(deps, job_id, Stage.MEDIA):
        job = await deps.store.snapshot(job_id)
        await port.prepare(job)
        plan = MediaPlan(storyboard, job, brand_of(state), deps.config.media.render_fps)
        resolver = await port.resolver(job)
        for scene in plan.scenes:
            await ensure_active(deps, job_id)
            for record in await resolver.resolve_scene(scene, plan.media_job(scene)):
                await announce(deps, job, record)
    return {}


async def job_media(deps: PipelineDependencies, state: PipelineState, job: JobSnapshot) -> JobMedia:
    brand = brand_of(state)
    if deps.media is None:
        return JobMedia(brand=brand)
    return JobMedia(await deps.media.inventory(job), brand)


def disclosure_of(inventory: MediaInventory, *, cloned_voice: bool) -> AiDisclosure:
    inputs = DisclosureInputs(
        photographic_generated_images=inventory.photographic_generated_images,
        generated_clips=inventory.generated_clips,
        cloned_voice=cloned_voice,
    )
    return compute_disclosure(inputs)
