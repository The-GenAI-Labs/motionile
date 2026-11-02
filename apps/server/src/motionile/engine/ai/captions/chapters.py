from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from motionile.engine.ai.fitting import ELLIPSIS, single_line, strip_characters
from motionile.engine.ai.material import SceneMaterial, format_timestamp

MIN_CHAPTERS: Final = 3
MIN_CHAPTER_MS: Final = 10_000
MAX_TITLE_CHARS: Final = 50
TITLE_FORBIDDEN: Final = "<>"
TITLE_TRAILING: Final = " .,:;-"


@dataclass(frozen=True, slots=True)
class Chapter:
    scene_id: str
    start_ms: int
    title: str


def chapter_title(text: str) -> str:
    cleaned = single_line(strip_characters(text, TITLE_FORBIDDEN)).rstrip(TITLE_TRAILING)
    if len(cleaned) <= MAX_TITLE_CHARS:
        return cleaned
    return cleaned[: MAX_TITLE_CHARS - 1].rstrip(TITLE_TRAILING) + ELLIPSIS


def title_for(scene: SceneMaterial, titles: Mapping[str, str]) -> str:
    chosen = chapter_title(titles.get(scene.scene_id, ""))
    return chosen or chapter_title(scene.goal) or f"Part {scene.position + 1}"


def merge_short(starts: Sequence[SceneMaterial], total_ms: int) -> list[SceneMaterial]:
    kept: list[SceneMaterial] = []
    for scene in starts:
        if kept and scene.start_ms - kept[-1].start_ms < MIN_CHAPTER_MS:
            continue
        kept.append(scene)
    while len(kept) > 1 and total_ms - kept[-1].start_ms < MIN_CHAPTER_MS:
        kept.pop()
    return kept


def build_chapters(scenes: Sequence[SceneMaterial], titles: Mapping[str, str]) -> list[Chapter]:
    if not scenes:
        return []
    total = scenes[-1].start_ms + scenes[-1].duration_ms
    kept = merge_short(scenes, total)
    if len(kept) < MIN_CHAPTERS:
        return []
    return [Chapter(scene.scene_id, scene.start_ms, title_for(scene, titles)) for scene in kept]


def render_chapters(chapters: Sequence[Chapter]) -> str:
    return "\n".join(f"{format_timestamp(chapter.start_ms)} {chapter.title}" for chapter in chapters)
