import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Annotated, Final

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from motionile.engine.ai.prompts.render import CANARY_VARIABLE, PromptRenderError, referenced_variables
from motionile.engine.ai.prompts.runtime_tables import render_runtime_tables
from motionile.engine.render.library_rules import load_library_rules
from motionile.engine.render.runtime.components import load_component_catalog

PROMPTS_ROOT = Path(__file__).parent
SYSTEM_DIRECTORY = PROMPTS_ROOT / "system"
PARTIALS_DIRECTORY_NAME: Final = "partials"
RUNTIME_REFERENCE_PATH = PROMPTS_ROOT / "runtime_reference.md"
RUNTIME_ONE_TWO_HEADING: Final = "## runtime@1.2 reference"
SOURCE_SUFFIX = ".md"
SECURITY_PREAMBLE: Final = "security-preamble@1"

PROMPT_KEYS: tuple[str, ...] = (
    "guard.input",
    "guard.output",
    "router.skills",
    "planner.storyboard",
    "critic.storyboard",
    "scene.module",
    "repair.scene",
    "review.vision",
    "memory.extract",
    "skills.scan",
    "search.decide",
    "captions.generate",
    "article.generate",
    "skills.summary",
    "media.screen",
    "media.query",
    "media.rank",
    "safety.likeness",
    "studio.agent",
)

FRONTMATTER = re.compile(r"\A---\n(?P<frontmatter>.*?)\n---\n(?P<body>.*)\Z", re.DOTALL)
PARTIAL_LINE = re.compile(r"^@partial (?P<reference>[^\n]*)$", re.MULTILINE)
PARTIAL_NAME_PATTERN: Final = r"^[a-z][a-z0-9-]{0,39}$"
PARTIAL_REFERENCE_PATTERN: Final = r"^[a-z][a-z0-9-]{0,39}@[1-9][0-9]{0,3}$"
MAX_PARTIALS: Final = 4

type VariableName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)]
type PartialReference = Annotated[str, Field(pattern=PARTIAL_REFERENCE_PATTERN, max_length=48)]


class PromptSourceError(Exception):
    pass


class PromptFrontmatter(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    key: Annotated[str, Field(pattern=r"^[a-z]+(\.[a-z]+)+$", max_length=64)]
    version: Annotated[int, Field(ge=1)]
    variables: list[VariableName]
    partials: Annotated[list[PartialReference], Field(max_length=MAX_PARTIALS)] = Field(
        default_factory=list[PartialReference]
    )


class PartialFrontmatter(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: Annotated[str, Field(pattern=PARTIAL_NAME_PATTERN, max_length=40)]
    version: Annotated[int, Field(ge=1, le=9999)]
    variables: list[VariableName]


@dataclass(frozen=True, slots=True)
class PromptPartial:
    name: str
    version: int
    variables: tuple[str, ...]
    body: str

    @property
    def reference(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def text(self) -> str:
        return self.body.rstrip("\n")


@dataclass(frozen=True, slots=True)
class PromptSource:
    key: str
    version: int
    variables: tuple[str, ...]
    body: str
    checksum: bytes
    partials: tuple[str, ...] = ()


def normalize_body(text: str) -> str:
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(lines).strip("\n") + "\n"


def body_checksum(body: str) -> bytes:
    return hashlib.sha256(normalize_body(body).encode("utf-8")).digest()


def split_frontmatter(text: str, *, origin: str) -> tuple[object, str]:
    match = FRONTMATTER.match(text.replace("\r\n", "\n").replace("\r", "\n"))
    if match is None:
        raise PromptSourceError(f"{origin}: the file must start with a frontmatter block")
    try:
        raw = yaml.safe_load(match["frontmatter"])
    except yaml.YAMLError as error:
        raise PromptSourceError(f"{origin}: the frontmatter is invalid") from error
    return raw, normalize_body(match["body"])


def referenced_in(body: str, *, origin: str) -> frozenset[str]:
    try:
        return referenced_variables(body)
    except PromptRenderError as error:
        raise PromptSourceError(f"{origin}: {error}") from error


def parse_partial_source(text: str, *, origin: str) -> PromptPartial:
    raw, body = split_frontmatter(text, origin=origin)
    try:
        frontmatter = PartialFrontmatter.model_validate(raw)
    except ValidationError as error:
        raise PromptSourceError(f"{origin}: the frontmatter is invalid") from error
    if PARTIAL_LINE.search(body):
        raise PromptSourceError(f"{origin}: a partial cannot include another partial")
    if referenced_in(body, origin=origin) != frozenset(frontmatter.variables):
        raise PromptSourceError(f"{origin}: the partial must declare exactly the variables it uses")
    return PromptPartial(
        name=frontmatter.name,
        version=frontmatter.version,
        variables=tuple(frontmatter.variables),
        body=body,
    )


def load_partials(directory: Path) -> Mapping[str, PromptPartial]:
    partials: dict[str, PromptPartial] = {}
    if not directory.is_dir():
        return partials
    for path in sorted(directory.glob(f"*{SOURCE_SUFFIX}")):
        partial = parse_partial_source(path.read_text(encoding="utf-8"), origin=f"partials/{path.name}")
        if path.name != f"{partial.name}{SOURCE_SUFFIX}":
            raise PromptSourceError(f"partials/{path.name}: the file name must equal the partial name")
        partials[partial.reference] = partial
    return partials


@cache
def shipped_partials() -> Mapping[str, PromptPartial]:
    return load_partials(SYSTEM_DIRECTORY / PARTIALS_DIRECTORY_NAME)


def expand_partials(
    body: str,
    declared: Sequence[str],
    partials: Mapping[str, PromptPartial],
    *,
    origin: str,
) -> str:
    if len(set(declared)) != len(declared):
        raise PromptSourceError(f"{origin}: the partials must be unique")
    used = [match["reference"] for match in PARTIAL_LINE.finditer(body)]
    if sorted(used) != sorted(declared):
        raise PromptSourceError(f"{origin}: every declared partial must be included exactly once, and only those")
    missing = sorted(reference for reference in declared if reference not in partials)
    if missing:
        raise PromptSourceError(f"{origin}: unknown partials {missing}")
    return normalize_body(PARTIAL_LINE.sub(lambda match: partials[match["reference"]].text, body))


def parse_prompt_source(
    text: str,
    *,
    origin: str,
    partials: Mapping[str, PromptPartial] | None = None,
) -> PromptSource:
    raw, template = split_frontmatter(text, origin=origin)
    try:
        frontmatter = PromptFrontmatter.model_validate(raw)
    except ValidationError as error:
        raise PromptSourceError(f"{origin}: the frontmatter is invalid") from error
    available = partials if partials is not None else shipped_partials()
    body = expand_partials(template, frontmatter.partials, available, origin=origin)
    if len(set(frontmatter.variables)) != len(frontmatter.variables):
        raise PromptSourceError(f"{origin}: the variables must be unique")
    referenced = referenced_in(body, origin=origin)
    declared = frozenset(frontmatter.variables)
    if declared != referenced:
        undeclared = sorted(referenced - declared)
        unused = sorted(declared - referenced)
        raise PromptSourceError(f"{origin}: undeclared variables {undeclared}, unused variables {unused}")
    if CANARY_VARIABLE not in declared:
        raise PromptSourceError(f"{origin}: the prompt must embed the canary")
    return PromptSource(
        key=frontmatter.key,
        version=frontmatter.version,
        variables=tuple(frontmatter.variables),
        body=body,
        checksum=hashlib.sha256(body.encode("utf-8")).digest(),
        partials=tuple(frontmatter.partials),
    )


def load_prompt_source(path: Path, partials: Mapping[str, PromptPartial] | None = None) -> PromptSource:
    source = parse_prompt_source(path.read_text(encoding="utf-8"), origin=path.name, partials=partials)
    if path.name != f"{source.key}{SOURCE_SUFFIX}":
        raise PromptSourceError(f"{path.name}: the file name must equal the key")
    return source


def load_prompt_sources(directory: Path = SYSTEM_DIRECTORY) -> tuple[PromptSource, ...]:
    partials = load_partials(directory / PARTIALS_DIRECTORY_NAME)
    sources = [load_prompt_source(path, partials) for path in sorted(directory.glob(f"*{SOURCE_SUFFIX}"))]
    keys = [source.key for source in sources]
    if len(set(keys)) != len(keys):
        raise PromptSourceError("prompt keys must be unique")
    return tuple(sorted(sources, key=lambda source: source.key))


def expand_draft_partials(body: str) -> str:
    available = shipped_partials()
    used = [match["reference"] for match in PARTIAL_LINE.finditer(body)]
    unknown = sorted(reference for reference in used if reference not in available)
    if unknown:
        raise PromptSourceError(f"unknown partials {unknown}")
    if len(set(used)) != len(used):
        raise PromptSourceError("a partial can be included only once")
    return expand_partials(body, used, available, origin="draft")


@cache
def required_partials() -> Mapping[str, tuple[PromptPartial, ...]]:
    available = shipped_partials()
    return {
        source.key: tuple(available[reference] for reference in source.partials) for source in load_prompt_sources()
    }


def missing_partials(key: str, body: str) -> tuple[str, ...]:
    return tuple(
        partial.reference for partial in required_partials().get(key, ()) if partial.text not in normalize_body(body)
    )


def split_runtime_reference(text: str) -> tuple[str, str]:
    normalized = normalize_body(text)
    marker = f"\n{RUNTIME_ONE_TWO_HEADING}\n"
    if normalized.count(marker) != 1:
        raise PromptSourceError(f"the runtime reference must hold one {RUNTIME_ONE_TWO_HEADING!r} section")
    base, section = normalized.split(marker)
    return normalize_body(base), normalize_body(f"{RUNTIME_ONE_TWO_HEADING}\n{section}")


@cache
def runtime_reference_parts() -> tuple[str, str]:
    return split_runtime_reference(RUNTIME_REFERENCE_PATH.read_text(encoding="utf-8"))


def load_runtime_reference() -> str:
    return runtime_reference_parts()[0]


@cache
def load_runtime_one_two_reference() -> str:
    base, section = runtime_reference_parts()
    tables = render_runtime_tables(section, load_library_rules(), load_component_catalog())
    return normalize_body(f"{base}\n{tables}")


def runtime_reference_for(*, runtime_one_two: bool) -> str:
    return load_runtime_one_two_reference() if runtime_one_two else load_runtime_reference()
