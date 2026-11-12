from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.ai.storyboard_v3 import StoryboardV3

CODE_SKILL: Final = "code-walkthrough"
MS_PER_SECOND: Final = 1_000
SECONDS_PER_MINUTE: Final = 60
MINUTES_PER_HOUR: Final = 60


@dataclass(frozen=True, slots=True)
class SceneMaterial:
    scene_id: str
    position: int
    goal: str
    narration: str
    start_ms: int
    duration_ms: int
    on_screen_text: tuple[str, ...] = ()
    key_terms: tuple[str, ...] = ()
    code_lines: tuple[str, ...] = ()
    citations: tuple[str, ...] = ()
    is_sources_card: bool = False


@dataclass(frozen=True, slots=True)
class SourceMaterial:
    chunk_id: str
    title: str
    uri: str | None
    heading: str | None
    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class PostMaterial:
    title: str
    summary: str
    language: str
    audience_level: str
    scenes: tuple[SceneMaterial, ...]
    sources: tuple[SourceMaterial, ...] = ()

    @property
    def spoken_scenes(self) -> tuple[SceneMaterial, ...]:
        return tuple(scene for scene in self.scenes if not scene.is_sources_card)

    @property
    def total_ms(self) -> int:
        return sum(scene.duration_ms for scene in self.scenes)

    @property
    def total_seconds(self) -> int:
        return round(self.total_ms / MS_PER_SECOND)

    @property
    def cited_sources(self) -> tuple[SourceMaterial, ...]:
        cited = {chunk for scene in self.scenes for chunk in scene.citations}
        return tuple(source for source in self.sources if source.chunk_id in cited)

    def sources_of(self, scene: SceneMaterial) -> tuple[SourceMaterial, ...]:
        return tuple(source for source in self.sources if source.chunk_id in scene.citations)

    @property
    def corpus(self) -> str:
        parts = [self.title, self.summary]
        for scene in self.scenes:
            parts.extend([scene.goal, scene.narration, *scene.on_screen_text, *scene.key_terms])
        parts.extend(source.text for source in self.sources)
        return "\n".join(parts)


def format_timestamp(milliseconds: int) -> str:
    total = milliseconds // MS_PER_SECOND
    minutes, seconds = divmod(total, SECONDS_PER_MINUTE)
    hours, minutes = divmod(minutes, MINUTES_PER_HOUR)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def material_from(
    storyboard: Storyboard | StoryboardV3,
    sources: Sequence[SourceMaterial] = (),
    durations_ms: Mapping[str, int] | None = None,
) -> PostMaterial:
    known = {source.chunk_id for source in sources}
    scenes: list[SceneMaterial] = []
    cursor = 0
    for scene in storyboard.scenes:
        duration = (durations_ms or {}).get(scene.id, scene.target_duration_ms)
        scenes.append(
            SceneMaterial(
                scene_id=scene.id,
                position=scene.position,
                goal=scene.goal,
                narration=scene.narration,
                start_ms=cursor,
                duration_ms=duration,
                on_screen_text=tuple(scene.on_screen_text),
                key_terms=tuple(scene.key_terms),
                code_lines=tuple(scene.on_screen_text) if CODE_SKILL in scene.visual_skills else (),
                citations=tuple(str(chunk) for chunk in scene.citations if str(chunk) in known),
                is_sources_card=scene.is_sources_card,
            )
        )
        cursor += duration
    return PostMaterial(
        title=storyboard.title,
        summary=storyboard.summary,
        language=storyboard.language,
        audience_level=storyboard.audience_level,
        scenes=tuple(scenes),
        sources=tuple(sources),
    )
