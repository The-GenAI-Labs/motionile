import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Final, cast
from uuid import UUID

from motionile.engine.ai.scenes.sources_card import card_duration_ms, card_text
from motionile.engine.ai.storyboard import (
    CITED_STORYBOARD_VERSION,
    MAX_SCENES,
    SOURCES_SCENE_ID,
    STORYBOARD_VERSION,
    Storyboard,
    StoryboardLimits,
    StoryboardScene,
)
from motionile.engine.ai.storyboard_v3 import SceneV3, StoryboardV3

RENAMED_SCENE_ID: Final = "sources-overview"
CARD_GOAL: Final = "Credit the sources used in this video."
CARD_BRIEF: Final = "Closing card that lists the sources used in this video. It is built by code."
CARD_LAYOUT_NOTE: Final = "A centered list of the sources."
CARD_RESERVE_MS: Final = 5_000


@dataclass(frozen=True, slots=True)
class CitationReport:
    cited_scenes: int
    dropped: int


def rebuilt[BoardT: Storyboard | StoryboardV3](
    storyboard: BoardT, scenes: Sequence[StoryboardScene], *, cited: bool
) -> BoardT:
    document: dict[str, Any] = storyboard.model_dump() | {"scenes": [scene.model_dump() for scene in scenes]}
    if isinstance(storyboard, StoryboardV3):
        return cast("BoardT", StoryboardV3.model_validate(document))
    document["version"] = CITED_STORYBOARD_VERSION if cited else STORYBOARD_VERSION
    return cast("BoardT", Storyboard.model_validate(document))


def is_cited(storyboard: Storyboard | StoryboardV3) -> bool:
    return isinstance(storyboard, StoryboardV3) or storyboard.version == CITED_STORYBOARD_VERSION


def prompt_json(storyboard: Storyboard | StoryboardV3) -> str:
    document = storyboard.model_dump(mode="json", by_alias=True)
    for scene in document["scenes"]:
        if not scene.get("citations"):
            scene.pop("citations", None)
    return json.dumps(document, ensure_ascii=False, separators=(",", ":"))


def without_sources_card[BoardT: Storyboard | StoryboardV3](storyboard: BoardT) -> BoardT:
    scenes = storyboard.planned_scenes
    if len(scenes) == len(storyboard.scenes):
        return storyboard
    renumbered = [scene.model_copy(update={"position": position}) for position, scene in enumerate(scenes)]
    return rebuilt(storyboard, renumbered, cited=is_cited(storyboard))


def rename_reserved_scene[BoardT: Storyboard | StoryboardV3](storyboard: BoardT) -> BoardT:
    if not any(scene.is_sources_card for scene in storyboard.scenes):
        return storyboard
    scenes = [
        scene.model_copy(update={"id": RENAMED_SCENE_ID}) if scene.is_sources_card else scene
        for scene in storyboard.scenes
    ]
    return rebuilt(storyboard, scenes, cited=is_cited(storyboard))


def apply_citations[BoardT: Storyboard | StoryboardV3](
    storyboard: BoardT, allowed: Collection[UUID]
) -> tuple[BoardT, CitationReport]:
    permitted = set(allowed)
    dropped = 0
    scenes: list[StoryboardScene] = []
    for scene in storyboard.scenes:
        kept = [chunk_id for chunk_id in scene.citations if chunk_id in permitted]
        dropped += len(scene.citations) - len(kept)
        scenes.append(scene.model_copy(update={"citations": kept}) if len(kept) != len(scene.citations) else scene)
    cited_scenes = sum(1 for scene in scenes if scene.citations)
    normalized = rebuilt(storyboard, scenes, cited=bool(permitted))
    return normalized, CitationReport(cited_scenes=cited_scenes, dropped=dropped)


def preserve_citations[BoardT: Storyboard | StoryboardV3](
    previous: Storyboard | StoryboardV3, edited: BoardT
) -> BoardT:
    earlier = {scene.id: scene for scene in previous.scenes}
    scenes: list[StoryboardScene] = []
    for scene in edited.scenes:
        known = earlier.get(scene.id)
        untouched = known is not None and known.narration == scene.narration and not scene.citations
        scenes.append(scene.model_copy(update={"citations": list(known.citations)}) if untouched and known else scene)
    cited = any(scene.citations for scene in scenes)
    return rebuilt(edited, scenes, cited=cited or is_cited(edited))


def sources_card_applies(target_duration_ms: int, max_duration_ms: int) -> bool:
    return target_duration_ms + CARD_RESERVE_MS <= max_duration_ms


def sources_card_scene(storyboard: Storyboard | StoryboardV3, limits: StoryboardLimits | None) -> StoryboardScene:
    text = card_text(storyboard.language)
    fields: dict[str, Any] = {
        "id": SOURCES_SCENE_ID,
        "position": len(storyboard.scenes),
        "goal": CARD_GOAL,
        "narration": text.narration,
        "visual_brief": CARD_BRIEF,
        "layout_notes": dict.fromkeys(storyboard.aspects, CARD_LAYOUT_NOTE),
        "target_duration_ms": card_duration_ms(storyboard.language, limits),
    }
    if isinstance(storyboard, StoryboardV3):
        return SceneV3(**fields)
    return StoryboardScene(**fields)


def append_sources_card[BoardT: Storyboard | StoryboardV3](
    storyboard: BoardT, limits: StoryboardLimits | None = None
) -> BoardT:
    if not storyboard.cited_chunk_ids or any(scene.is_sources_card for scene in storyboard.scenes):
        return storyboard
    if len(storyboard.scenes) >= MAX_SCENES:
        return storyboard
    card = sources_card_scene(storyboard, limits)
    return rebuilt(storyboard, [*storyboard.scenes, card], cited=True)
