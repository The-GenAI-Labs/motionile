import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Annotated, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, ValidationError
from pydantic.alias_generators import to_camel

from motionile.engine.render.models import RenderEngineError
from motionile.engine.render.runtime.component_props import (
    PropProblem,
    PropsSchemaError,
    Schema,
    prop_problems,
    validate_schema,
)

COMPONENTS_DIRECTORY = "components"
CATALOG_NAME = "catalog.json"
RUNTIME_V1_2_DIRECTORY = "v1_2"
COMPONENT_NAME_PATTERN = r"^[a-z][A-Za-z0-9]{1,39}$"
SCRIPT_PATH_PATTERN = r"^components/[a-z][a-z0-9-]{0,39}\.js$"
SCHEMA_PATH_PATTERN = r"^schemas/[a-z][A-Za-z0-9]{1,39}\.json$"
MAX_COMPONENTS = 64
MAX_EXAMPLES = 8
MAX_COMPONENT_WEIGHT = 100

type ComponentName = Annotated[str, StringConstraints(pattern=COMPONENT_NAME_PATTERN)]


class ComponentCatalogError(RenderEngineError):
    code = "component_catalog_invalid"


class CatalogModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="forbid",
        frozen=True,
    )


class CatalogEntry(CatalogModel):
    name: ComponentName
    group: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,39}$")]
    script: Annotated[str, StringConstraints(pattern=SCRIPT_PATH_PATTERN)]
    schema_path: Annotated[str, StringConstraints(pattern=SCHEMA_PATH_PATTERN)] = Field(alias="schema")
    description: Annotated[str, StringConstraints(min_length=1, max_length=400)]
    render_cost_weight: Annotated[int, Field(ge=1, le=MAX_COMPONENT_WEIGHT)]
    libraries: Annotated[tuple[str, ...], Field(max_length=4)] = ()
    asset_props: Annotated[tuple[str, ...], Field(max_length=4)] = ()
    composed_props: Annotated[tuple[str, ...], Field(max_length=4)] = ()
    static: bool = False
    examples: Annotated[tuple[dict[str, JsonValue], ...], Field(max_length=MAX_EXAMPLES)] = ()


class CatalogDocument(CatalogModel):
    version: Literal[1]
    components: Annotated[tuple[CatalogEntry, ...], Field(max_length=MAX_COMPONENTS)]


@dataclass(frozen=True)
class ComponentSpec:
    name: str
    group: str
    script: str
    description: str
    render_cost_weight: int
    schema: Schema
    libraries: tuple[str, ...] = ()
    asset_props: tuple[str, ...] = ()
    composed_props: tuple[str, ...] = ()
    static: bool = False
    examples: tuple[Mapping[str, JsonValue], ...] = ()

    def problems(self, props: Mapping[str, JsonValue]) -> list[PropProblem]:
        supplied = sorted(name for name in props if name in self.composed_props)
        if supplied:
            return [PropProblem(name, "is written by the composer") for name in supplied]
        return prop_problems(dict(props), self.schema)


@dataclass(frozen=True)
class ComponentCatalog:
    components: Mapping[str, ComponentSpec]

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self.components))

    def get(self, name: str) -> ComponentSpec | None:
        return self.components.get(name)

    def scripts(self, names: Iterable[str]) -> tuple[str, ...]:
        wanted = {self.components[name].script for name in names if name in self.components}
        return tuple(sorted(wanted))

    def weight(self, names: Iterable[str]) -> int:
        return sum(self.components[name].render_cost_weight for name in names if name in self.components)


EMPTY_CATALOG = ComponentCatalog(components={})


def read_json(node: Traversable) -> JsonValue:
    try:
        return cast("JsonValue", json.loads(node.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        raise ComponentCatalogError(f"{node.name} is not readable JSON") from error


def entry_spec(entry: CatalogEntry, root: Traversable) -> ComponentSpec:
    raw = read_json(root.joinpath(*entry.schema_path.split("/")))
    if not isinstance(raw, dict):
        raise ComponentCatalogError(f"The schema of {entry.name} is not an object")
    try:
        validate_schema(raw)
    except PropsSchemaError as error:
        raise ComponentCatalogError(f"The schema of {entry.name} is not supported: {error}") from error
    if raw.get("type") != "object" or raw.get("additionalProperties") is not False:
        raise ComponentCatalogError(f"The schema of {entry.name} must be a closed object")
    for example in entry.examples:
        problems = prop_problems(dict(example), raw)
        if problems:
            raise ComponentCatalogError(f"An example of {entry.name} does not match its schema")
    return ComponentSpec(
        name=entry.name,
        group=entry.group,
        script=entry.script,
        description=entry.description,
        render_cost_weight=entry.render_cost_weight,
        schema=raw,
        libraries=entry.libraries,
        asset_props=entry.asset_props,
        composed_props=entry.composed_props,
        static=entry.static,
        examples=entry.examples,
    )


def read_component_catalog(root: Traversable) -> ComponentCatalog:
    catalog_file = root.joinpath(CATALOG_NAME)
    if not catalog_file.is_file():
        return EMPTY_CATALOG
    try:
        document = CatalogDocument.model_validate(read_json(catalog_file))
    except ValidationError as error:
        raise ComponentCatalogError(f"The component catalog is invalid: {error.error_count()} problem(s)") from error
    specs: dict[str, ComponentSpec] = {}
    for entry in document.components:
        if entry.name in specs:
            raise ComponentCatalogError(f"The component catalog lists {entry.name} twice")
        specs[entry.name] = entry_spec(entry, root)
    return ComponentCatalog(components=specs)


def default_components_root() -> Traversable:
    return resources.files("motionile.engine.render.runtime").joinpath(RUNTIME_V1_2_DIRECTORY, COMPONENTS_DIRECTORY)


@lru_cache(maxsize=1)
def load_component_catalog() -> ComponentCatalog:
    return read_component_catalog(default_components_root())


def load_component_catalog_from(directory: Path) -> ComponentCatalog:
    return read_component_catalog(cast("Traversable", directory))
