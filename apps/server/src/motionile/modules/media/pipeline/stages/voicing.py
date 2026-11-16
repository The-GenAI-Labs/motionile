import asyncio
from pathlib import Path

from motionile.core.storage.base import ObjectNotFoundError
from motionile.engine.ai.storyboard import SOURCES_SCENE_ID
from motionile.engine.audio.narration import SceneAudio, assemble_narration, silence_wav, silent_scene
from motionile.engine.render.media import BRAND_INTRO_SCENE_ID, BRAND_OUTRO_SCENE_ID
from motionile.modules.media.domain import RenderFailureCode, RenderStage
from motionile.modules.media.pipeline.context import (
    NARRATION,
    PADDING_FIELD,
    UPLOAD_CHECKPOINT,
    PipelineDeps,
    RenderRun,
    StageResult,
)
from motionile.modules.media.pipeline.failures import RenderFailedError
from motionile.modules.media.pipeline.narrator import SceneNarrator
from motionile.modules.media.render_options import SceneScript, SynthesizeNarration, UploadedScene

NARRATION_NAME = "narration.json"
BRAND_FIELD = "brandMs"
CARD_FIELD = "sourcesCardMs"
WAV_CONTENT_TYPE = "audio/wav"
JSON_CONTENT_TYPE = "application/json"
BRAND_SCENE_IDS = frozenset({BRAND_INTRO_SCENE_ID, BRAND_OUTRO_SCENE_ID})
CARD_SCENE_IDS = frozenset({SOURCES_SCENE_ID})


def scene_name(index: int) -> str:
    return f"scene-{index}.wav"


def check_limit(spoken_ms: int, limit: int) -> None:
    if spoken_ms > limit:
        raise RenderFailedError(
            RenderFailureCode.DURATION_LIMIT_EXCEEDED,
            f"The narration lasts at least {spoken_ms} ms; the limit is {limit} ms.",
        )


async def write_silence(scene_id: str, duration_ms: int, destination: Path) -> SceneAudio:
    await asyncio.to_thread(destination.write_bytes, silence_wav(duration_ms))
    return silent_scene(scene_id, duration_ms, destination)


def scenes_ms(scenes: list[SceneAudio], padding_ms: int, scene_ids: frozenset[str]) -> int:
    total = 0
    last = len(scenes) - 1
    for index, scene in enumerate(scenes):
        if scene.id in scene_ids:
            total += scene.duration_ms + (padding_ms if index < last else 0)
    return total


def brand_scene_ms(scenes: list[SceneAudio], padding_ms: int) -> int:
    return scenes_ms(scenes, padding_ms, BRAND_SCENE_IDS)


def card_scene_ms(scenes: list[SceneAudio], padding_ms: int) -> int:
    return scenes_ms(scenes, padding_ms, CARD_SCENE_IDS)


class VoicingStage:
    stage = RenderStage.VOICING

    def __init__(self, deps: PipelineDeps) -> None:
        self._deps = deps

    async def execute(self, run: RenderRun) -> StageResult:
        deps = self._deps
        padding = deps.settings.render.scene_padding_ms
        limit = deps.settings.render.max_duration_ms
        narration = run.options.narration
        narrator = SceneNarrator(deps.speech, run.toolchain, deps.transcriber, run.toolchain.config.tools)
        scenes: list[SceneAudio] = []
        spoken_ms = 0
        intro_ms, outro_ms = run.options.intro_ms, run.options.outro_ms
        if intro_ms is not None:
            scenes.append(await write_silence(BRAND_INTRO_SCENE_ID, intro_ms, run.workspace.path(scene_name(0))))
            spoken_ms += intro_ms + padding
        offset = len(scenes)
        total = len(narration.scenes) + offset + (1 if outro_ms is not None else 0)
        for position, scene in enumerate(narration.scenes):
            index = position + offset
            await run.checkpoint()
            destination = run.workspace.path(scene_name(index))
            if isinstance(narration, SynthesizeNarration) and isinstance(scene, SceneScript):
                audio = await narrator.synthesized(
                    run.owner_id,
                    narration.voice,
                    scene.scene_id,
                    scene.text,
                    destination,
                    pronunciation=run.options.pronunciation,
                )
            elif isinstance(scene, UploadedScene):
                audio = await self._uploaded(run, narrator, scene, destination)
            else:
                raise TypeError("the narration scene does not match the narration mode")
            scenes.append(audio)
            spoken_ms += audio.duration_ms + (padding if index < total - 1 else 0)
            check_limit(spoken_ms, limit)
            await run.progress.update(RenderStage.VOICING, (index + 1) / total)
        if outro_ms is not None:
            scenes.append(
                await write_silence(BRAND_OUTRO_SCENE_ID, outro_ms, run.workspace.path(scene_name(total - 1)))
            )
            spoken_ms += outro_ms
            check_limit(spoken_ms, limit)
        document = assemble_narration(scenes, padding)
        keys: dict[str, str] = {}
        for index in range(total):
            key = run.workspace.key(scene_name(index))
            await run.workspace.put_file(key, run.workspace.path(scene_name(index)), WAV_CONTENT_TYPE)
            keys[f"scene-{index}"] = key
        narration_key = run.workspace.key(NARRATION_NAME)
        await run.workspace.put_bytes(
            narration_key, document.model_dump_json(by_alias=True).encode("utf-8"), JSON_CONTENT_TYPE
        )
        keys[NARRATION] = narration_key
        run.narration = document
        return StageResult(
            keys=keys,
            data={
                PADDING_FIELD: padding,
                "durationMs": document.total_duration_ms,
                BRAND_FIELD: brand_scene_ms(scenes, padding),
                CARD_FIELD: card_scene_ms(scenes, padding),
            },
            columns={"duration_ms": document.total_duration_ms},
        )

    async def _uploaded(
        self, run: RenderRun, narrator: SceneNarrator, scene: UploadedScene, destination: Path
    ) -> SceneAudio:
        key = run.checkpoint_keys(UPLOAD_CHECKPOINT).get(scene.scene_id)
        if key is None:
            raise ObjectNotFoundError(scene.scene_id)
        source = await run.workspace.get_bytes(key)
        return await narrator.uploaded(scene.scene_id, scene.text, source, key.rsplit("/", 1)[-1], destination)
