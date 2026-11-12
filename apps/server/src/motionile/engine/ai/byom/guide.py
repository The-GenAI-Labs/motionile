from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Final

from pydantic import JsonValue, TypeAdapter

from motionile.engine.ai.scenes.models import SceneModule, SceneModuleV2
from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.render.library_rules import LibraryRule, load_library_rules
from motionile.engine.render.runtime.components import ComponentSpec, load_component_catalog
from motionile.engine.render.runtime.libraries import load_library_registry

GUIDE_ROOT: Final = Path(__file__).parent
CONTRACT_PATH: Final = GUIDE_ROOT / "contract.md"
CONTRACT_V1_2_PATH: Final = GUIDE_ROOT / "contract_v1_2.md"
GUIDE_PATH: Final = GUIDE_ROOT / "guide.md"
SELECTION_PATH: Final = GUIDE_ROOT / "libraries.md"
RUNTIME_VERSION: Final = "runtime@1"
RUNTIME_V1_2_VERSION: Final = "runtime@1.2"
STORYBOARD_SCHEMA_VERSION: Final = "storyboard@2"
SCENE_MODULE_SCHEMA_VERSION: Final = "scene-module@1"
SCENE_MODULE_V2_SCHEMA_VERSION: Final = "scene-module@2"
SCHEMA_DIALECT: Final = "https://json-schema.org/draft/2020-12/schema"

type JsonSchema = dict[str, JsonValue]

SCHEMA_ADAPTER: TypeAdapter[JsonSchema] = TypeAdapter(JsonSchema)


@dataclass(frozen=True, slots=True)
class AuthoringGuide:
    runtime_version: str
    runtime_contract: str
    guide: str
    storyboard_schema: JsonSchema
    scene_module_schema: JsonSchema
    runtime_one_two_contract: str
    scene_module_v2_schema: JsonSchema
    library_registry: JsonSchema
    component_catalog: JsonSchema
    library_selection: str


def read_markdown(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").strip() + "\n"


@cache
def runtime_contract() -> str:
    return read_markdown(CONTRACT_PATH)


@cache
def runtime_one_two_contract() -> str:
    return read_markdown(CONTRACT_V1_2_PATH)


@cache
def guide_text() -> str:
    return read_markdown(GUIDE_PATH)


@cache
def library_selection_text() -> str:
    return read_markdown(SELECTION_PATH)


def described_schema(model: type[Storyboard] | type[SceneModule] | type[SceneModuleV2], identifier: str) -> JsonSchema:
    schema = SCHEMA_ADAPTER.validate_python(model.model_json_schema(by_alias=True, mode="validation"))
    return {"$schema": SCHEMA_DIALECT, "$id": f"motionile://schemas/{identifier}", **schema}


def storyboard_schema() -> JsonSchema:
    return described_schema(Storyboard, STORYBOARD_SCHEMA_VERSION)


def scene_module_schema() -> JsonSchema:
    return described_schema(SceneModule, SCENE_MODULE_SCHEMA_VERSION)


def scene_module_v2_schema() -> JsonSchema:
    return described_schema(SceneModuleV2, SCENE_MODULE_V2_SCHEMA_VERSION)


def names(values: frozenset[str]) -> list[JsonValue]:
    return list[JsonValue](sorted(values))


def library_entry(rule: LibraryRule, licence: str, licence_url: str | None) -> JsonSchema:
    return {
        "name": rule.name,
        "version": rule.version,
        "license": licence,
        "licenseUrl": licence_url,
        "exposedGlobals": names(rule.exposed_globals),
        "adapter": rule.adapter,
        "capabilities": names(rule.capabilities),
        "renderCostWeight": rule.weight,
        "bannedApis": names(rule.banned_apis),
    }


@cache
def library_registry() -> JsonSchema:
    rules = load_library_rules()
    registry = load_library_registry()
    entries: list[JsonValue] = []
    for rule in rules.ordered(rules.names()):
        manifest = registry.get(rule.name)
        entries.append(library_entry(rule, manifest.license, manifest.license_url))
    return {"runtime": RUNTIME_V1_2_VERSION, "libraries": entries}


def component_entry(spec: ComponentSpec) -> JsonSchema:
    properties = spec.schema.get("properties")
    public_schema: JsonSchema = dict(spec.schema)
    if isinstance(properties, dict) and spec.composed_props:
        public_schema["properties"] = {
            key: value for key, value in properties.items() if key not in spec.composed_props
        }
    return {
        "name": spec.name,
        "group": spec.group,
        "description": spec.description,
        "libraries": list[JsonValue](spec.libraries),
        "renderCostWeight": spec.render_cost_weight,
        "assetProps": list[JsonValue](spec.asset_props),
        "static": spec.static,
        "propsSchema": public_schema,
        "examples": list[JsonValue]([dict(example) for example in spec.examples]),
    }


@cache
def component_catalog() -> JsonSchema:
    catalog = load_component_catalog()
    components: list[JsonValue] = [
        component_entry(spec) for name in catalog.names() if (spec := catalog.get(name)) is not None
    ]
    return {"runtime": RUNTIME_V1_2_VERSION, "components": components}


def authoring_guide() -> AuthoringGuide:
    return AuthoringGuide(
        runtime_version=RUNTIME_VERSION,
        runtime_contract=runtime_contract(),
        guide=guide_text(),
        storyboard_schema=storyboard_schema(),
        scene_module_schema=scene_module_schema(),
        runtime_one_two_contract=runtime_one_two_contract(),
        scene_module_v2_schema=scene_module_v2_schema(),
        library_registry=library_registry(),
        component_catalog=component_catalog(),
        library_selection=library_selection_text(),
    )
