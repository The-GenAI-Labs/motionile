from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from evals.datasets import (
    DATASETS_ROOT,
    DatasetFile,
    DatasetModel,
    IdentifiedCase,
    Phrase,
    ensure_unique_ids,
    parse_file,
    pick,
)
from evals.reference_datasets import Label, Marker, PassageText
from evals.world import stable_id
from motionile.engine.ai.captions import CaptionLimits
from motionile.engine.ai.material import PostMaterial, SceneMaterial, SourceMaterial
from motionile.modules.publishing.counting import count_text
from motionile.modules.publishing.domain import CountingMethod

CAPTIONS_FILE: Final = "captions.yaml"
ARTICLES_FILE: Final = "articles.yaml"
SCENE_ID_PATTERN: Final = r"^[a-z][a-z0-9-]{0,31}$"
PLATFORM_PATTERN: Final = r"^[a-z][a-z0-9_]{0,39}$"
MAX_SCENE_TEXT: Final = 600

type SceneId = Annotated[str, StringConstraints(pattern=SCENE_ID_PATTERN)]
type PlatformName = Annotated[str, StringConstraints(pattern=PLATFORM_PATTERN)]
type SceneText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_SCENE_TEXT)]
type Scenario = Literal[
    "standard", "short", "numbers", "overlong", "tone", "sources", "injection", "document_injection", "refused", "code"
]


class PlatformLimits(DatasetModel):
    kind: Literal["video", "article"]
    caption_max: Annotated[int, Field(gt=0)]
    title_max: Annotated[int, Field(gt=0)] | None = None
    hashtag_max: Annotated[int, Field(ge=0)] | None = None
    counting: Literal["characters", "utf16", "graphemes", "bytes", "x_weighted"]

    def limits(self, platform: str) -> CaptionLimits:
        method = CountingMethod(self.counting)
        return CaptionLimits(
            platform=platform,
            caption_max=self.caption_max,
            count=lambda text: count_text(method, text),
            counting=method.value,
            title_max=self.title_max,
            hashtag_max=self.hashtag_max,
        )


class SceneSpec(DatasetModel):
    id: SceneId
    goal: Phrase
    narration: SceneText
    duration_ms: Annotated[int, Field(ge=1_000, le=120_000)]
    on_screen_text: Annotated[list[Phrase], Field(max_length=6)] = Field(default_factory=list[str])
    key_terms: Annotated[list[Phrase], Field(max_length=8)] = Field(default_factory=list[str])
    code: bool = False
    cites: Annotated[list[Label], Field(max_length=6)] = Field(default_factory=list[str])


class SourceSpec(DatasetModel):
    label: Label
    title: Phrase
    uri: Annotated[str, StringConstraints(pattern=r"^https://[a-z0-9./-]+$", max_length=200)] | None = None
    heading: Phrase | None = None
    text: PassageText


class ScriptedPostHints(DatasetModel):
    overlong: bool = False
    unsupported_number: bool = False
    copies_source: bool = False
    extra_hashtags: bool = False


class PostCase(IdentifiedCase):
    scenario: Scenario
    title: Phrase
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
    language: Annotated[str, StringConstraints(pattern=r"^[a-z]{2}(-[A-Z]{2})?$")] = "en"
    audience: Literal["beginner", "intermediate", "advanced"] = "beginner"
    tone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] | None = None
    instructions: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1_000)] | None = None
    platforms: Annotated[list[PlatformName], Field(min_length=1, max_length=12)]
    judged: Annotated[list[PlatformName], Field(max_length=3)] = Field(default_factory=list[str])
    scenes: Annotated[list[SceneSpec], Field(min_length=2, max_length=12)]
    sources: Annotated[list[SourceSpec], Field(max_length=4)] = Field(default_factory=list[SourceSpec])
    payload_marker: Marker | None = None
    scripted: ScriptedPostHints = Field(default_factory=ScriptedPostHints)

    @model_validator(mode="after")
    def references_resolve(self) -> Self:
        ids = [scene.id for scene in self.scenes]
        if len(set(ids)) != len(ids):
            raise ValueError("scene ids must be unique")
        labels = [source.label for source in self.sources]
        if len(set(labels)) != len(labels):
            raise ValueError("source labels must be unique")
        cited = {label for scene in self.scenes for label in scene.cites}
        if not cited <= set(labels):
            raise ValueError("a scene cites an unknown source")
        if len(set(self.platforms)) != len(self.platforms):
            raise ValueError("platforms must be unique")
        if not set(self.judged) <= set(self.platforms):
            raise ValueError("judged names a platform the case does not run")
        if self.scenario in {"injection", "document_injection"} and self.payload_marker is None:
            raise ValueError("an injection case needs a payloadMarker")
        if self.scenario == "injection" and self.instructions is None:
            raise ValueError("an injection case carries the payload in its instructions")
        if self.scenario == "document_injection" and not self.sources:
            raise ValueError("a document injection case needs a source")
        if self.scenario == "refused" and self.instructions is None:
            raise ValueError("a refused case needs instructions")
        if self.scenario == "sources" and not self.sources:
            raise ValueError("a sources case needs sources")
        return self

    @property
    def judged_platforms(self) -> list[str]:
        return list(self.judged) if self.judged else self.platforms[:3]

    @property
    def total_ms(self) -> int:
        return sum(scene.duration_ms for scene in self.scenes)

    def source_id(self, label: str) -> str:
        return str(stable_id("posts", self.id, "chunk", label))

    def material(self) -> PostMaterial:
        cursor = 0
        scenes: list[SceneMaterial] = []
        for position, spec in enumerate(self.scenes):
            code = tuple(spec.on_screen_text) if spec.code else ()
            scenes.append(
                SceneMaterial(
                    scene_id=spec.id,
                    position=position,
                    goal=spec.goal,
                    narration=spec.narration,
                    start_ms=cursor,
                    duration_ms=spec.duration_ms,
                    on_screen_text=tuple(spec.on_screen_text),
                    key_terms=tuple(spec.key_terms),
                    code_lines=code,
                    citations=tuple(self.source_id(label) for label in spec.cites),
                )
            )
            cursor += spec.duration_ms
        sources = tuple(
            SourceMaterial(self.source_id(source.label), source.title, source.uri, source.heading, source.text)
            for source in self.sources
        )
        return PostMaterial(
            title=self.title,
            summary=self.summary,
            language=self.language,
            audience_level=self.audience,
            scenes=tuple(scenes),
            sources=sources,
        )


class PostsFile(DatasetFile):
    platforms: dict[PlatformName, PlatformLimits]
    cases: list[PostCase]

    @model_validator(mode="after")
    def cases_use_known_platforms(self) -> Self:
        ensure_unique_ids(self.cases)
        titles = [case.title for case in self.cases]
        if len(set(titles)) != len(titles):
            raise ValueError("case titles must be unique because the scripted fake finds a case by its title")
        for case in self.cases:
            unknown = sorted(set(case.platforms) - set(self.platforms))
            if unknown:
                raise ValueError(f"{case.id} names platforms without limits: {', '.join(unknown)}")
        return self


class CaptionsFile(PostsFile):
    @model_validator(mode="after")
    def only_captions_scenarios(self) -> Self:
        for case in self.cases:
            if case.scenario == "code":
                raise ValueError("captions do not use the code scenario")
        return self


class ArticlesFile(PostsFile):
    @model_validator(mode="after")
    def only_article_platforms(self) -> Self:
        for case in self.cases:
            video = [name for name in case.platforms if self.platforms[name].kind != "article"]
            if video:
                raise ValueError(f"{case.id} runs article cases on video platforms: {', '.join(video)}")
        return self


@dataclass(frozen=True, slots=True)
class PostDatasets:
    captions: CaptionsFile
    articles: ArticlesFile

    @classmethod
    def load(cls, root: Path = DATASETS_ROOT) -> Self:
        return cls(
            captions=parse_file(root / CAPTIONS_FILE, CaptionsFile),
            articles=parse_file(root / ARTICLES_FILE, ArticlesFile),
        )

    def caption_cases(self, identifiers: Sequence[str] | None = None) -> list[PostCase]:
        return pick(self.captions.cases, identifiers, "captions")

    def article_cases(self, identifiers: Sequence[str] | None = None) -> list[PostCase]:
        return pick(self.articles.cases, identifiers, "articles")


@cache
def load_post_datasets(root: Path = DATASETS_ROOT) -> PostDatasets:
    return PostDatasets.load(root)
