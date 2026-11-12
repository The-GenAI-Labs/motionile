import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, JsonValue, StringConstraints, model_validator

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.job_options import SceneIdentifier
from motionile.engine.render.runtime.libraries import LibraryName

SCENE_MODULE_VERSION: Literal[1] = 1
SCENE_MODULE_V2_VERSION: Literal[2] = 2
SCENE_ROOT_CLASS_PREFIX = "mo-s-"
ASSET_ID_PATTERN = r"^[a-z][a-z0-9-]{0,31}$"
MAX_BUILDER_CHARS = 20_000
MAX_CSS_CHARS = 20_000
MAX_ASSET_CHARS = 60_000
MAX_ASSETS = 8
MAX_MODULE_CHARS = 120_000
MAX_DECLARED_LIBRARIES = 10
MAX_COMPONENTS = 6
MAX_COMPONENT_PROPS_CHARS = 20_000
COMPONENT_ID_PATTERN = r"^[a-z][a-z0-9-]{0,31}$"
COMPONENT_NAME_PATTERN = r"^[a-z][A-Za-z0-9]{1,39}$"
DEFAULT_MAX_LIBRARIES_PER_SCENE = 3
DEFAULT_MAX_JOB_WEIGHT = 60
DEFAULT_MAX_LIBRARY_BYTES = 6 * 1024 * 1024

type BuilderBody = Annotated[str, StringConstraints(min_length=1, max_length=MAX_BUILDER_CHARS)]
type ScopedCss = Annotated[str, StringConstraints(max_length=MAX_CSS_CHARS)]
type AssetIdentifier = Annotated[str, StringConstraints(pattern=ASSET_ID_PATTERN)]
type ComponentIdentifier = Annotated[str, StringConstraints(strip_whitespace=True, pattern=COMPONENT_ID_PATTERN)]
type ComponentName = Annotated[str, StringConstraints(strip_whitespace=True, pattern=COMPONENT_NAME_PATTERN)]


def scene_root_class(scene_id: str) -> str:
    return f"{SCENE_ROOT_CLASS_PREFIX}{scene_id}"


class SceneAsset(AiModel):
    id: AssetIdentifier
    svg: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_ASSET_CHARS)]


class SceneModule(AiModel):
    version: Literal[1] = SCENE_MODULE_VERSION
    scene_id: SceneIdentifier
    builder: BuilderBody
    css: ScopedCss = ""
    assets: Annotated[list[SceneAsset], Field(max_length=MAX_ASSETS)] = Field(default_factory=list[SceneAsset])

    @model_validator(mode="after")
    def assets_are_unique_and_bounded(self) -> "SceneModule":
        identifiers = [asset.id for asset in self.assets]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("asset IDs must be unique")
        total = len(self.builder) + len(self.css) + sum(len(asset.svg) for asset in self.assets)
        if total > MAX_MODULE_CHARS:
            raise ValueError(f"a scene module may hold at most {MAX_MODULE_CHARS} characters")
        return self

    @property
    def root_class(self) -> str:
        return scene_root_class(self.scene_id)


def props_chars(props: dict[str, JsonValue]) -> int:
    return len(json.dumps(props, ensure_ascii=False, separators=(",", ":")))


class ComponentUse(AiModel):
    model_config = ConfigDict(str_strip_whitespace=False)

    id: ComponentIdentifier
    name: ComponentName
    props: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])

    @model_validator(mode="after")
    def props_are_bounded(self) -> "ComponentUse":
        if props_chars(self.props) > MAX_COMPONENT_PROPS_CHARS:
            raise ValueError(f"component props may hold at most {MAX_COMPONENT_PROPS_CHARS} characters")
        return self


class SceneModuleV2(AiModel):
    version: Literal[2] = SCENE_MODULE_V2_VERSION
    scene_id: SceneIdentifier
    builder: BuilderBody
    css: ScopedCss = ""
    assets: Annotated[list[SceneAsset], Field(max_length=MAX_ASSETS)] = Field(default_factory=list[SceneAsset])
    libraries: Annotated[list[LibraryName], Field(max_length=MAX_DECLARED_LIBRARIES)] = Field(
        default_factory=list[LibraryName]
    )
    components: Annotated[list[ComponentUse], Field(max_length=MAX_COMPONENTS)] = Field(
        default_factory=list[ComponentUse]
    )

    @model_validator(mode="after")
    def declarations_are_unique_and_bounded(self) -> "SceneModuleV2":
        identifiers = [asset.id for asset in self.assets]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("asset IDs must be unique")
        if len(set(self.libraries)) != len(self.libraries):
            raise ValueError("libraries must be unique")
        component_ids = [component.id for component in self.components]
        if len(set(component_ids)) != len(component_ids):
            raise ValueError("component IDs must be unique")
        if module_chars(self) > MAX_MODULE_CHARS:
            raise ValueError(f"a scene module may hold at most {MAX_MODULE_CHARS} characters")
        return self

    @property
    def root_class(self) -> str:
        return scene_root_class(self.scene_id)


type AnySceneModule = Annotated[SceneModule | SceneModuleV2, Field(discriminator="version")]
type ComposableModule = SceneModule | SceneModuleV2


def module_chars(module: ComposableModule) -> int:
    total = len(module.builder) + len(module.css) + sum(len(asset.svg) for asset in module.assets)
    if isinstance(module, SceneModuleV2):
        total += sum(props_chars(component.props) for component in module.components)
    return total


def declared_libraries(module: ComposableModule) -> tuple[str, ...]:
    return tuple(module.libraries) if isinstance(module, SceneModuleV2) else ()


def declared_components(module: ComposableModule) -> tuple[ComponentUse, ...]:
    return tuple(module.components) if isinstance(module, SceneModuleV2) else ()


@dataclass(frozen=True, slots=True)
class SceneBudgets:
    max_libraries_per_scene: int = DEFAULT_MAX_LIBRARIES_PER_SCENE
    max_components_per_scene: int = MAX_COMPONENTS
    max_job_weight: int = DEFAULT_MAX_JOB_WEIGHT
    max_library_bytes: int = DEFAULT_MAX_LIBRARY_BYTES

    def __post_init__(self) -> None:
        if self.max_libraries_per_scene < 0 or self.max_components_per_scene < 0:
            raise ValueError("scene budgets must not be negative")
        if self.max_job_weight < 1 or self.max_library_bytes < 0:
            raise ValueError("job budgets must be positive")


class StaticFindingCode(StrEnum):
    BUILDER_SYNTAX = "builder_syntax"
    BUILDER_IDENTIFIER = "builder_identifier"
    BUILDER_FORBIDDEN_SYNTAX = "builder_forbidden_syntax"
    CSS_SYNTAX = "css_syntax"
    CSS_UNSCOPED = "css_unscoped"
    CSS_FORBIDDEN = "css_forbidden"
    ASSET_INVALID = "asset_invalid"
    ASSET_UNKNOWN = "asset_unknown"
    ASSET_REFERENCE = "asset_reference"
    MODULE_TOO_LARGE = "module_too_large"
    LIBRARY_UNKNOWN = "library_unknown"
    LIBRARY_UNDECLARED = "library_undeclared"
    LIBRARY_BANNED_API = "library_banned_api"
    LIBRARY_BUDGET_EXCEEDED = "library_budget_exceeded"
    LIBRARY_SEED_REQUIRED = "library_seed_required"
    COMPONENT_UNKNOWN = "component_unknown"
    COMPONENT_PROPS_INVALID = "component_props_invalid"


class StaticFinding(AiModel):
    code: StaticFindingCode
    message: str
    line: int | None = None
    detail: str | None = None


ROOT_CLASS_PATTERN = re.compile(rf"^{re.escape(SCENE_ROOT_CLASS_PREFIX)}[a-z][a-z0-9-]{{0,31}}$")
