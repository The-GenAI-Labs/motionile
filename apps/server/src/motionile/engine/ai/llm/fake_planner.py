import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final
from uuid import UUID

from motionile.engine.ai.job_options import DEFAULT_VIDEO_TYPE, AspectName
from motionile.engine.ai.storyboard import (
    MAX_SCENES,
    MAX_VISUAL_BRIEF_CHARS,
    MIN_SCENES,
    Storyboard,
    StoryboardLimits,
    StoryboardScene,
)
from motionile.engine.ai.storyboard_v3 import STORYBOARD_V3_VERSION, StoryboardV3

SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
REFERENCE_ID: Final = re.compile(r'<reference_document\b[^>]*?\sid="([0-9a-fA-F-]{36})"')
MEMORY_BLOCK: Final = re.compile(r"<user_memory(?:\s[^>]*)?>(.*?)</user_memory(?:\s[^>]*)?>", re.DOTALL)
SKILL_BLOCK: Final = re.compile(r"<user_skill\b[^>]*>(.*?)</user_skill(?:\s[^>]*)?>", re.DOTALL)
VIDEO_TYPE_LINE: Final = re.compile(r"^videoType: ([a-z0-9]+(?:-[a-z0-9]+)*)$", re.MULTILINE)
MARKER: Final = re.compile(r"\bmarker-[a-z0-9]+\b", re.IGNORECASE)
FIELDS_BLOCK: Final = re.compile(r"<format_fields\b[^>]*>(.*?)</format_fields(?:\s[^>]*)?>", re.DOTALL)
FIELD_LINE: Final = re.compile(r"^(Product name|Event|Call to action): (.+)$", re.MULTILINE)
MAX_HOOK_WORDS: Final = 4
MEMORY_NOTE: Final = "Tailored to the saved preferences of the viewer."
SKILL_NOTE: Final = "Style marker:"
MAX_CITATIONS_PER_SCENE: Final = 2
MAX_SUMMARY_CHARS: Final = 600
SECONDS_PER_SCENE = 14
RATE_MARGIN = 0.15
PLANNER_TOPICS: dict[str, tuple[str, ...]] = {
    "dns": ("dns", "domain name"),
    "binary-search": ("binary search",),
    "photosynthesis": ("photosynthesis",),
}


def video_type_in(blocks: Sequence[str]) -> str:
    for block in blocks:
        found = VIDEO_TYPE_LINE.search(block)
        if found is not None:
            return found[1]
    return DEFAULT_VIDEO_TYPE


def as_storyboard_v3(storyboard: Storyboard, video_type: str) -> StoryboardV3:
    document = storyboard.model_dump() | {"version": STORYBOARD_V3_VERSION, "video_type": video_type}
    return StoryboardV3.model_validate(document)


class FixtureTooSmallError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class FormatCues:
    hook: str | None = None
    cta: str | None = None


@dataclass(frozen=True, slots=True)
class PlannerReferences:
    chunk_ids: tuple[UUID, ...] = ()
    has_memory: bool = False
    memory_markers: tuple[str, ...] = ()
    skill_markers: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PlannerRequest:
    duration_ms: int
    aspects: Sequence[AspectName]
    language: str
    style: str | None
    references: PlannerReferences = field(default_factory=PlannerReferences)
    cues: FormatCues = field(default_factory=FormatCues)


def markers_in(blocks: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(marker.lower() for block in blocks for marker in MARKER.findall(block)))


def references_in(blocks: Sequence[str]) -> PlannerReferences:
    joined = chr(10).join(blocks)
    memories = MEMORY_BLOCK.findall(joined)
    skills = SKILL_BLOCK.findall(joined)
    chunk_ids = tuple(dict.fromkeys(UUID(value) for value in REFERENCE_ID.findall(joined)))
    return PlannerReferences(
        chunk_ids=chunk_ids,
        has_memory=bool(memories),
        memory_markers=markers_in(memories),
        skill_markers=markers_in(skills),
    )


def as_sentence(text: str, max_words: int | None = None) -> str:
    words = text.split()[:max_words]
    return f"{' '.join(words).rstrip('.!?,;:')}."


def format_cues_in(blocks: Sequence[str]) -> FormatCues:
    for block in blocks:
        found = FIELDS_BLOCK.search(block)
        if found is None:
            continue
        values = {name: value.strip() for name, value in FIELD_LINE.findall(found[1])}
        name = values.get("Product name") or values.get("Event")
        cta = values.get("Call to action")
        return FormatCues(
            hook=as_sentence(name, MAX_HOOK_WORDS) if name else None,
            cta=as_sentence(cta) if cta else None,
        )
    return FormatCues()


def planner_fixture_for(topic: str | None) -> str:
    if topic is None:
        return "default"
    normalized = topic.lower().replace("-", " ").replace("_", " ")
    for name, keywords in PLANNER_TOPICS.items():
        if any(keyword in normalized for keyword in keywords):
            return name
    return "default"


def split_sentences(narration: str) -> list[str]:
    return [sentence for sentence in SENTENCE_BOUNDARY.split(narration.strip()) if sentence]


def count_words(sentence: str) -> int:
    return len(sentence.split())


def scene_count_for(seconds: float, available: int) -> int:
    wanted = max(MIN_SCENES, math.ceil(seconds / SECONDS_PER_SCENE))
    return min(wanted, MAX_SCENES, available)


def spread_indexes(count: int, available: int) -> list[int]:
    return [int(position * (available - 1) / (count - 1) + 0.5) for position in range(count)]


def choose_sentences(
    pools: Sequence[list[str]], seconds: float, limits: StoryboardLimits, reserved_words: int = 0
) -> list[list[str]]:
    low = (limits.min_words_per_second + RATE_MARGIN) * seconds - reserved_words
    high = (limits.max_words_per_second - RATE_MARGIN) * seconds - reserved_words
    taken = [1] * len(pools)
    total = sum(count_words(pool[0]) for pool in pools)
    rank = 1
    while total < low and rank < max(len(pool) for pool in pools):
        for index, pool in enumerate(pools):
            if total >= low:
                break
            if taken[index] == rank and rank < len(pool) and total + count_words(pool[rank]) <= high:
                taken[index] += 1
                total += count_words(pool[rank])
        rank += 1
    chosen = [pool[:count] for pool, count in zip(pools, taken, strict=True)]
    if total < low:
        total += fill_with_a_partial_sentence(pools, taken, chosen, math.ceil(low - total))
    if not low <= total <= high:
        raise FixtureTooSmallError(f"the fixture yields {total} words for {seconds:.0f} seconds")
    return chosen


def fill_with_a_partial_sentence(
    pools: Sequence[list[str]], taken: Sequence[int], chosen: list[list[str]], missing: int
) -> int:
    for index, pool in enumerate(pools):
        if taken[index] >= len(pool):
            continue
        words = pool[taken[index]].split()
        if len(words) < missing:
            continue
        chosen[index] = [*chosen[index], f"{' '.join(words[:missing]).rstrip(',;:.')}."]
        return missing
    return 0


def split_durations(word_counts: Sequence[int], duration_ms: int) -> list[int]:
    total_words = sum(word_counts)
    durations = [round(words / total_words * duration_ms) for words in word_counts]
    durations[-1] = duration_ms - sum(durations[:-1])
    return durations


def cited_ids(references: PlannerReferences, position: int) -> list[UUID]:
    ids = references.chunk_ids
    if not ids:
        return []
    count = min(MAX_CITATIONS_PER_SCENE, len(ids))
    return list(dict.fromkeys(ids[(position + offset) % len(ids)] for offset in range(count)))


def memory_summary(summary: str, references: PlannerReferences) -> str:
    if not references.has_memory:
        return summary
    note = " ".join([MEMORY_NOTE, *references.memory_markers])
    return f"{summary[: MAX_SUMMARY_CHARS - len(note) - 1].rstrip()} {note}"


def skill_brief(brief: str, references: PlannerReferences) -> str:
    if not references.skill_markers:
        return brief
    return " ".join([brief, SKILL_NOTE, *references.skill_markers])[:MAX_VISUAL_BRIEF_CHARS]


def scale_storyboard(source: Storyboard, request: PlannerRequest, limits: StoryboardLimits) -> Storyboard:
    seconds = request.duration_ms / 1000
    count = scene_count_for(seconds, len(source.scenes))
    chosen: list[StoryboardScene] = [source.scenes[index] for index in spread_indexes(count, len(source.scenes))]
    cues = request.cues
    pools = [split_sentences(scene.narration) for scene in chosen]
    if cues.hook is not None:
        pools[0] = [cues.hook, *pools[0][1:]]
    sentences = choose_sentences(pools, seconds, limits, count_words(cues.cta) if cues.cta is not None else 0)
    if cues.cta is not None:
        sentences[-1] = [*sentences[-1], cues.cta]
    narrations = [" ".join(parts) for parts in sentences]
    durations = split_durations([count_words(text) for text in narrations], request.duration_ms)
    scenes = [
        StoryboardScene(
            id=scene.id,
            position=position,
            goal=scene.goal,
            narration=narration,
            visual_brief=skill_brief(scene.visual_brief, request.references),
            layout_notes={
                aspect: scene.layout_notes.get(aspect) or next(iter(scene.layout_notes.values()))
                for aspect in request.aspects
            },
            visual_skills=scene.visual_skills,
            key_terms=scene.key_terms,
            on_screen_text=scene.on_screen_text,
            target_duration_ms=duration,
            citations=cited_ids(request.references, position),
        )
        for position, (scene, narration, duration) in enumerate(zip(chosen, narrations, durations, strict=True))
    ]
    return Storyboard(
        title=source.title,
        summary=memory_summary(source.summary, request.references),
        audience_level=source.audience_level,
        language=request.language,
        target_duration_ms=request.duration_ms,
        aspects=list(request.aspects),
        style_skill=request.style or source.style_skill,
        scenes=scenes,
    )
