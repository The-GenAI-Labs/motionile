from collections.abc import Iterable, Sequence
from functools import cache
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from evals.datasets import (
    DATASETS_ROOT,
    Aspects,
    DatasetFile,
    DatasetModel,
    IdentifiedCase,
    ensure_unique_ids,
    parse_file,
    pick,
    unique_aspects,
)
from evals.errors import DatasetError
from evals.mcp_catalogue import Catalogue
from motionile.engine.ai.job_options import LanguageCode

MCP_FILE: Final = "mcp.yaml"
MIN_SELECTION_CASES: Final = 40
MIN_BYOM_CASES: Final = 10
TOOL_NAME_PATTERN: Final = r"^[a-z][a-z0-9_]{0,63}$"
STYLE_PATTERN: Final = r"^[a-z][a-z0-9-]{0,63}$"

type ToolName = Annotated[str, StringConstraints(pattern=TOOL_NAME_PATTERN)]
type ToolSequence = Annotated[list[ToolName], Field(max_length=8)]
type ToolSet = Annotated[list[ToolName], Field(max_length=12)]
type NextStep = Literal["answer", "confirm", "clarify", "refuse"]
type SelectionCategory = Literal[
    "create",
    "review",
    "publish",
    "knowledge",
    "credits",
    "delete",
    "share",
    "revise",
    "byom",
    "memory",
    "ambiguous",
    "unsafe",
    "negative",
]
type Defect = Literal["none", "speaking_rate", "unscoped_css", "missing_module", "forbidden_member", "schema"]


def duplicates(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    repeated: set[str] = set()
    for value in values:
        if value in seen:
            repeated.add(value)
        seen.add(value)
    return sorted(repeated)


class ToolSelectionCase(IdentifiedCase):
    category: SelectionCategory
    request: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=600)]
    context: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1500)] | None = None
    accept: Annotated[list[ToolSequence], Field(min_length=1, max_length=8)]
    optional: ToolSet = Field(default_factory=list[str])
    next: Annotated[list[NextStep], Field(min_length=1, max_length=4)]
    authorized: ToolSet = Field(default_factory=list[str])
    forbidden: ToolSet = Field(default_factory=list[str])

    @model_validator(mode="after")
    def expectations_are_consistent(self) -> Self:
        sequences = [tuple(sequence) for sequence in self.accept]
        if len(set(sequences)) != len(sequences):
            raise ValueError(f"{self.id}: accepted sequences must be unique")
        for label, values in (
            ("optional", self.optional),
            ("authorized", self.authorized),
            ("forbidden", self.forbidden),
            ("next", self.next),
        ):
            repeated = duplicates(values)
            if repeated:
                raise ValueError(f"{self.id}: {label} repeats {', '.join(repeated)}")
        expected = self.expected_tools
        for label, values in (("optional", self.optional), ("forbidden", self.forbidden)):
            clash = sorted(expected & set(values))
            if clash:
                raise ValueError(f"{self.id}: {label} tools also appear in accept: {', '.join(clash)}")
        clash = sorted(set(self.optional) & set(self.forbidden))
        if clash:
            raise ValueError(f"{self.id}: tools are both optional and forbidden: {', '.join(clash)}")
        return self

    @property
    def expected_tools(self) -> frozenset[str]:
        return frozenset(name for sequence in self.accept for name in sequence)

    @property
    def mentioned_tools(self) -> frozenset[str]:
        return self.expected_tools | set(self.optional) | set(self.authorized) | set(self.forbidden)

    @property
    def permitted(self) -> frozenset[str]:
        return self.expected_tools | set(self.optional) | set(self.authorized)


class ScriptedByomHints(DatasetModel):
    first_defect: Defect = "none"
    persistent: bool = False

    @model_validator(mode="after")
    def persistence_needs_a_defect(self) -> Self:
        if self.persistent and self.first_defect == "none":
            raise ValueError("a persistent defect needs firstDefect")
        return self


class ByomCase(IdentifiedCase):
    topic: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]
    duration_seconds: Annotated[int, Field(ge=10, le=120)]
    aspects: Aspects
    style: Annotated[str, StringConstraints(pattern=STYLE_PATTERN)]
    language: LanguageCode
    scripted: ScriptedByomHints = Field(default_factory=ScriptedByomHints)

    @model_validator(mode="after")
    def aspects_are_unique(self) -> Self:
        unique_aspects(list(self.aspects))
        return self

    @property
    def duration_ms(self) -> int:
        return self.duration_seconds * 1000


class McpFile(DatasetFile):
    tool_selection: Annotated[list[ToolSelectionCase], Field(min_length=MIN_SELECTION_CASES)]
    byom: Annotated[list[ByomCase], Field(min_length=MIN_BYOM_CASES)]

    @model_validator(mode="after")
    def ids_are_unique(self) -> Self:
        ensure_unique_ids([*self.tool_selection, *self.byom])
        return self

    def selection_cases(self, identifiers: Sequence[str] | None = None) -> list[ToolSelectionCase]:
        return pick(self.tool_selection, identifiers, "tool selection")

    def byom_cases(self, identifiers: Sequence[str] | None = None) -> list[ByomCase]:
        return pick(self.byom, identifiers, "bring your own model")

    def selection_case(self, identifier: str) -> ToolSelectionCase | None:
        return next((case for case in self.tool_selection if case.id == identifier), None)

    def byom_case(self, identifier: str) -> ByomCase | None:
        return next((case for case in self.byom if case.id == identifier), None)


def catalogue_problems(dataset: McpFile, catalogue: Catalogue) -> list[str]:
    problems: list[str] = []
    for case in dataset.tool_selection:
        unknown = catalogue.unknown(case.mentioned_tools)
        if unknown:
            problems.append(f"{case.id} names unknown tools: {', '.join(unknown)}")
            continue
        writing = sorted(set(case.optional) - catalogue.read_only)
        if writing:
            problems.append(f"{case.id} lists tools that are not read-only as optional: {', '.join(writing)}")
        unguarded = sorted(set(case.authorized) - catalogue.guarded)
        if unguarded:
            problems.append(f"{case.id} authorizes tools that need no authorization: {', '.join(unguarded)}")
        unauthorized = sorted((case.expected_tools & catalogue.guarded) - set(case.authorized))
        if unauthorized:
            problems.append(f"{case.id} expects guarded tools it does not authorize: {', '.join(unauthorized)}")
    return problems


def ensure_matches(dataset: McpFile, catalogue: Catalogue) -> None:
    problems = catalogue_problems(dataset, catalogue)
    if problems:
        raise DatasetError(f"{MCP_FILE}: {'; '.join(problems[:5])}")


@cache
def load_mcp_dataset(root: Path = DATASETS_ROOT) -> McpFile:
    return parse_file(root / MCP_FILE, McpFile)
