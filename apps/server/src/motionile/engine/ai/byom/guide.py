from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Final

from pydantic import JsonValue, TypeAdapter

from motionile.engine.ai.scenes.models import SceneModule
from motionile.engine.ai.storyboard import Storyboard

GUIDE_ROOT: Final = Path(__file__).parent
CONTRACT_PATH: Final = GUIDE_ROOT / "contract.md"
GUIDE_PATH: Final = GUIDE_ROOT / "guide.md"
RUNTIME_VERSION: Final = "runtime@1"
STORYBOARD_SCHEMA_VERSION: Final = "storyboard@2"
SCENE_MODULE_SCHEMA_VERSION: Final = "scene-module@1"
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


def read_markdown(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").strip() + "\n"


@cache
def runtime_contract() -> str:
    return read_markdown(CONTRACT_PATH)


@cache
def guide_text() -> str:
    return read_markdown(GUIDE_PATH)


def described_schema(model: type[Storyboard] | type[SceneModule], identifier: str) -> JsonSchema:
    schema = SCHEMA_ADAPTER.validate_python(model.model_json_schema(by_alias=True, mode="validation"))
    return {"$schema": SCHEMA_DIALECT, "$id": f"motionile://schemas/{identifier}", **schema}


def storyboard_schema() -> JsonSchema:
    return described_schema(Storyboard, STORYBOARD_SCHEMA_VERSION)


def scene_module_schema() -> JsonSchema:
    return described_schema(SceneModule, SCENE_MODULE_SCHEMA_VERSION)


def authoring_guide() -> AuthoringGuide:
    return AuthoringGuide(
        runtime_version=RUNTIME_VERSION,
        runtime_contract=runtime_contract(),
        guide=guide_text(),
        storyboard_schema=storyboard_schema(),
        scene_module_schema=scene_module_schema(),
    )
