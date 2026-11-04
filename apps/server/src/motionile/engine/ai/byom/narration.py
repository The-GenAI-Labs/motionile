from typing import Final

from motionile.engine.ai.storyboard import Storyboard, StoryboardLimits, StoryboardScene
from motionile.engine.audio.narration_models import NarrationDocument, NarrationScene, NarrationWord

LEAD_OUT_MS: Final = 300


def spoken_window_ms(scene: StoryboardScene, limits: StoryboardLimits) -> int:
    return max(1, min(limits.spoken_duration_ms(scene.narration), scene.target_duration_ms - LEAD_OUT_MS))


def estimated_scene(index: int, scene: StoryboardScene, start_ms: int, limits: StoryboardLimits) -> NarrationScene:
    texts = scene.narration.split()
    slot = spoken_window_ms(scene, limits) / len(texts)
    words = tuple(
        NarrationWord(
            index=position,
            text=text,
            start_ms=start_ms + round(position * slot),
            end_ms=start_ms + round((position + 1) * slot),
            scene_start_ms=round(position * slot),
            scene_end_ms=round((position + 1) * slot),
        )
        for position, text in enumerate(texts)
    )
    return NarrationScene(
        id=scene.id,
        index=index,
        start_ms=start_ms,
        duration_ms=scene.target_duration_ms,
        text=scene.narration,
        words=words,
    )


def estimated_narration(storyboard: Storyboard, limits: StoryboardLimits) -> NarrationDocument:
    scenes: list[NarrationScene] = []
    cursor = 0
    for index, scene in enumerate(storyboard.scenes):
        built = estimated_scene(index, scene, cursor, limits)
        scenes.append(built)
        cursor += built.duration_ms
    return NarrationDocument(total_duration_ms=cursor, scenes=tuple(scenes))
