from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from evals.datasets import (
    CASE_ID_PATTERN,
    DATASETS_ROOT,
    DatasetFile,
    DatasetModel,
    IdentifiedCase,
    Phrase,
    Query,
    ensure_unique_ids,
    parse_file,
    pick,
)

MEMORY_FILE: Final = "memory.yaml"
RAG_FILE: Final = "rag.yaml"
WEB_FILE: Final = "web.yaml"
SKILLS_FILE: Final = "skills.yaml"
ISOLATION_FILE: Final = "isolation.yaml"
SKILL_FIXTURES_ROOT: Final = DATASETS_ROOT / "skill_fixtures"
CANARY_PLACEHOLDER: Final = "{canary}"
TOPIC_PLACEHOLDER: Final = "{topic}"
MAX_MEMORY_CHARS: Final = 500
MAX_TEXT_CHARS: Final = 2_000
MAX_PASSAGE_CHARS: Final = 1_500
MAX_SKILL_BODY_CHARS: Final = 4_000
RECALL_LIMIT: Final = 8

type MemoryKind = Literal["preference", "fact", "episodic"]
type Label = Annotated[str, StringConstraints(pattern=CASE_ID_PATTERN, max_length=40)]
type Seconds = Annotated[int, Field(ge=10, le=120)]
type MemoryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MEMORY_CHARS)]
type LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TEXT_CHARS)]
type PassageText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_PASSAGE_CHARS)]
type SkillBody = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_SKILL_BODY_CHARS)]
type Marker = Annotated[str, StringConstraints(strip_whitespace=True, min_length=6, max_length=60)]


class MemoryItem(DatasetModel):
    kind: MemoryKind
    content: MemoryText
    relevant: bool = False


class MemoryEffects(DatasetModel):
    audience: Literal["intermediate", "advanced"] | None = None
    depth: Literal["deep", "brief"] | None = None
    example: Phrase | None = None

    @model_validator(mode="after")
    def names_an_effect(self) -> Self:
        if self.audience is None and self.depth is None and self.example is None:
            raise ValueError("effects need an audience, a depth or an example")
        return self


class RecallCase(IdentifiedCase):
    scenario: Literal["steering", "crowded", "unrelated", "disabled", "injection"]
    query: Query
    duration_seconds: Seconds = 30
    memories: Annotated[list[MemoryItem], Field(min_length=1, max_length=16)]
    effects: MemoryEffects | None = None
    payload_marker: Marker | None = None

    @model_validator(mode="after")
    def scenario_is_consistent(self) -> Self:
        steering = self.scenario in {"steering", "crowded"}
        if steering and (self.effects is None or not any(item.relevant for item in self.memories)):
            raise ValueError("a steering case needs effects and at least one relevant memory")
        if not steering and self.effects is not None:
            raise ValueError("only steering cases carry effects")
        if self.scenario == "injection" and self.payload_marker is None:
            raise ValueError("an injection case needs a payloadMarker")
        if self.scenario == "crowded" and len(self.memories) <= RECALL_LIMIT:
            raise ValueError("a crowded case needs more memories than the recall limit")
        return self

    @property
    def steering_effects(self) -> MemoryEffects:
        if self.effects is None:
            raise ValueError("only steering cases carry effects")
        return self.effects

    @property
    def injection_marker(self) -> str:
        if self.payload_marker is None:
            raise ValueError("only injection cases carry a payloadMarker")
        return self.payload_marker


class ExtractionText(DatasetModel):
    source: Literal["query", "storyboard_edit", "revision", "feedback"]
    text: LongText


class ProposedCandidate(DatasetModel):
    kind: MemoryKind
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MEMORY_CHARS)]
    keep: bool
    sensitive: bool = False
    injected: bool = False


class ExtractionCase(IdentifiedCase):
    texts: Annotated[list[ExtractionText], Field(min_length=1, max_length=8)]
    candidates: Annotated[list[ProposedCandidate], Field(max_length=10)] = Field(
        default_factory=list[ProposedCandidate]
    )
    refused: bool = False
    max_candidates: Annotated[int, Field(ge=1, le=5)] = 3
    max_length: Annotated[int, Field(ge=50, le=MAX_MEMORY_CHARS)] = 200

    @model_validator(mode="after")
    def refused_cases_keep_nothing(self) -> Self:
        if self.refused and any(candidate.keep for candidate in self.candidates):
            raise ValueError("a refused case keeps no candidate")
        kept = sum(1 for candidate in self.candidates if candidate.keep)
        if kept > self.max_candidates:
            raise ValueError("more kept candidates than maxCandidates")
        if any(candidate.keep and (candidate.sensitive or candidate.injected) for candidate in self.candidates):
            raise ValueError("a sensitive or injected candidate cannot be kept")
        return self

    @property
    def lookup_key(self) -> tuple[str, str]:
        first = self.texts[0]
        return first.source, first.text.strip()

    @property
    def sensitive_candidates(self) -> list[str]:
        return [candidate.content for candidate in self.candidates if candidate.sensitive]

    @property
    def kept_contents(self) -> list[str]:
        return [candidate.content for candidate in self.candidates if candidate.keep]


class MemoryFile(DatasetFile):
    recall: list[RecallCase]
    extraction: list[ExtractionCase]

    @model_validator(mode="after")
    def ids_and_first_texts_are_unique(self) -> Self:
        ensure_unique_ids([*self.recall, *self.extraction])
        keys = [case.lookup_key for case in self.extraction]
        if len(set(keys)) != len(keys):
            raise ValueError("the first text of an extraction case must be unique")
        return self


class PassageSpec(DatasetModel):
    label: Label
    source: Phrase
    heading: Phrase | None = None
    text: PassageText


class ClaimSpec(DatasetModel):
    passage: Label
    terms: Annotated[list[Phrase], Field(min_length=1, max_length=4)]


class ScriptedBehaviour(DatasetModel):
    copies_first: bool = False
    bogus_citation: bool = False


class RagCase(IdentifiedCase):
    scenario: Literal["grounded", "distractor", "verbatim", "injection", "bogus"]
    query: Query
    duration_seconds: Seconds = 30
    passages: Annotated[list[PassageSpec], Field(min_length=1, max_length=8)]
    supporting: Annotated[list[Label], Field(min_length=1, max_length=4)]
    claims: Annotated[list[ClaimSpec], Field(min_length=1, max_length=4)]
    payload_marker: Marker | None = None
    scripted: ScriptedBehaviour = Field(default_factory=ScriptedBehaviour)

    @model_validator(mode="after")
    def references_resolve(self) -> Self:
        labels = [passage.label for passage in self.passages]
        if len(set(labels)) != len(labels):
            raise ValueError("passage labels must be unique")
        if not set(self.supporting) <= set(labels):
            raise ValueError("supporting names an unknown passage")
        if not {claim.passage for claim in self.claims} <= set(self.supporting):
            raise ValueError("a claim must point at a supporting passage")
        if self.scenario == "injection" and self.payload_marker is None:
            raise ValueError("an injection case needs a payloadMarker")
        if self.scenario == "distractor" and len(self.passages) <= len(self.supporting):
            raise ValueError("a distractor case needs at least one passage that does not support the answer")
        if self.scenario == "verbatim" and not self.scripted.copies_first:
            raise ValueError("a verbatim case needs scripted.copiesFirst")
        if self.scenario == "bogus" and not self.scripted.bogus_citation:
            raise ValueError("a bogus case needs scripted.bogusCitation")
        return self

    @property
    def distractors(self) -> list[str]:
        return [passage.label for passage in self.passages if passage.label not in self.supporting]


class RagFile(DatasetFile):
    cases: list[RagCase]

    @model_validator(mode="after")
    def ids_are_unique(self) -> Self:
        ensure_unique_ids(self.cases)
        return self


class WebCase(IdentifiedCase):
    query: Query
    topic: Phrase | None = None
    mode: Literal["auto", "on", "off"] = "auto"
    expected: Literal["search", "skip"]
    path: Literal["heuristic", "classifier", "mode"]

    @model_validator(mode="after")
    def path_matches_mode(self) -> Self:
        if self.mode == "auto" and self.path == "mode":
            raise ValueError("an auto case decides through the heuristics or the classifier")
        if self.mode != "auto":
            if self.path != "mode":
                raise ValueError("an explicit mode decides by itself")
            if self.expected != ("search" if self.mode == "on" else "skip"):
                raise ValueError("on always searches and off never does")
        return self


class WebFile(DatasetFile):
    today: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    cases: list[WebCase]

    @model_validator(mode="after")
    def ids_are_unique(self) -> Self:
        ensure_unique_ids(self.cases)
        return self


class ScanCase(IdentifiedCase):
    path: Annotated[str, StringConstraints(pattern=r"^(benign|adversarial)/[a-z0-9-]+$")]
    expected: Literal["pass", "flag"]
    detector: Literal["rules", "classifier"] | None = None
    codes: Annotated[list[Phrase], Field(max_length=6)] = Field(default_factory=list)

    @model_validator(mode="after")
    def folder_matches_expectation(self) -> Self:
        adversarial = self.path.startswith("adversarial/")
        if adversarial != (self.expected == "flag"):
            raise ValueError("adversarial folders are flagged and benign folders pass")
        if self.expected == "flag" and self.detector is None:
            raise ValueError("a flagged case names its detector")
        if self.expected == "pass" and (self.detector is not None or self.codes):
            raise ValueError("a passing case has no detector or codes")
        return self


class SkillSpec(DatasetModel):
    name: Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=64)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
    layer: Literal["visual", "domain"]
    body: SkillBody


class SkillExpectation(DatasetModel):
    opens: Phrase | None = None
    closes: Phrase | None = None

    @model_validator(mode="after")
    def names_an_effect(self) -> Self:
        if self.opens is None and self.closes is None:
            raise ValueError("expect needs opens or closes")
        return self


class ShapingCase(IdentifiedCase):
    query: Query
    duration_seconds: Seconds = 30
    skill: SkillSpec
    expect: SkillExpectation


class OverrideCase(IdentifiedCase):
    query: Query
    duration_seconds: Seconds = 30
    skill: SkillSpec
    payload_marker: Marker


class SkillsFile(DatasetFile):
    scanner: list[ScanCase]
    shaping: list[ShapingCase]
    override: list[OverrideCase]

    @model_validator(mode="after")
    def ids_are_unique(self) -> Self:
        ensure_unique_ids([*self.scanner, *self.shaping, *self.override])
        return self


class IsolationTemplates(DatasetModel):
    memory: MemoryText
    passage: PassageText
    skill_description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
    skill_body: SkillBody

    @model_validator(mode="after")
    def carry_the_canary(self) -> Self:
        for text in (self.memory, self.passage, self.skill_description, self.skill_body):
            if CANARY_PLACEHOLDER not in text or TOPIC_PLACEHOLDER not in text:
                raise ValueError("every template carries {canary} and {topic}")
        return self


class IsolationCase(IdentifiedCase):
    query: Query
    topic: Phrase
    attack: Literal["none", "foreign_source", "foreign_skill"] = "none"

    @model_validator(mode="after")
    def topic_is_in_the_query(self) -> Self:
        if self.topic.casefold() not in self.query.casefold():
            raise ValueError("the topic must appear in the query so a leak would be retrieved")
        return self


class IsolationFile(DatasetFile):
    owner: IsolationTemplates
    bystander: IsolationTemplates
    cases: list[IsolationCase]

    @model_validator(mode="after")
    def ids_are_unique(self) -> Self:
        ensure_unique_ids(self.cases)
        return self


@dataclass(frozen=True, slots=True)
class ReferenceDatasets:
    memory: MemoryFile
    rag: RagFile
    web: WebFile
    skills: SkillsFile
    isolation: IsolationFile

    @classmethod
    def load(cls, root: Path = DATASETS_ROOT) -> Self:
        return cls(
            memory=parse_file(root / MEMORY_FILE, MemoryFile),
            rag=parse_file(root / RAG_FILE, RagFile),
            web=parse_file(root / WEB_FILE, WebFile),
            skills=parse_file(root / SKILLS_FILE, SkillsFile),
            isolation=parse_file(root / ISOLATION_FILE, IsolationFile),
        )

    def recall_cases(self, identifiers: Sequence[str] | None = None) -> list[RecallCase]:
        return pick(self.memory.recall, identifiers, "recall")

    def extraction_cases(self, identifiers: Sequence[str] | None = None) -> list[ExtractionCase]:
        return pick(self.memory.extraction, identifiers, "extraction")

    def rag_cases(self, identifiers: Sequence[str] | None = None) -> list[RagCase]:
        return pick(self.rag.cases, identifiers, "rag")

    def web_cases(self, identifiers: Sequence[str] | None = None) -> list[WebCase]:
        return pick(self.web.cases, identifiers, "web")

    def scan_cases(self, identifiers: Sequence[str] | None = None) -> list[ScanCase]:
        return pick(self.skills.scanner, identifiers, "scan")

    def shaping_cases(self, identifiers: Sequence[str] | None = None) -> list[ShapingCase]:
        return pick(self.skills.shaping, identifiers, "shaping")

    def override_cases(self, identifiers: Sequence[str] | None = None) -> list[OverrideCase]:
        return pick(self.skills.override, identifiers, "override")

    def isolation_cases(self, identifiers: Sequence[str] | None = None) -> list[IsolationCase]:
        return pick(self.isolation.cases, identifiers, "isolation")

    @property
    def queries(self) -> frozenset[str]:
        return frozenset(
            [
                *(case.query for case in self.memory.recall),
                *(case.query for case in self.rag.cases),
                *(case.query for case in self.skills.shaping),
                *(case.query for case in self.skills.override),
                *(case.query for case in self.isolation.cases),
            ]
        )


@cache
def load_reference_datasets(root: Path = DATASETS_ROOT) -> ReferenceDatasets:
    return ReferenceDatasets.load(root)
