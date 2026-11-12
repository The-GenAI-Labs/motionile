from collections.abc import Sequence
from dataclasses import dataclass
from math import ceil
from typing import Annotated, Final, cast

from pydantic import Discriminator, JsonValue, Tag, TypeAdapter

from motionile.engine.ai.scenes.models import SCENE_MODULE_V2_VERSION, ComposableModule, SceneModule, SceneModuleV2
from motionile.engine.ai.scenes.static_checks import scene_weight
from motionile.engine.render.library_rules import LibraryRules, load_library_rules
from motionile.engine.render.runtime.components import ComponentCatalog, load_component_catalog

MAX_TIMEOUT_SCALE: Final = 4
V1_TAG: Final = "1"
V2_TAG: Final = "2"


def module_version_tag(value: object) -> str:
    if isinstance(value, dict):
        version = cast("dict[str, object]", value).get("version")
    else:
        version = getattr(value, "version", None)
    return V2_TAG if version == SCENE_MODULE_V2_VERSION else V1_TAG


type SubmittedSceneModule = Annotated[
    Annotated[SceneModule, Tag(V1_TAG)] | Annotated[SceneModuleV2, Tag(V2_TAG)],
    Discriminator(module_version_tag),
]

SCENE_MODULE_ADAPTER: Final = TypeAdapter[ComposableModule](SubmittedSceneModule)


def parse_scene_module(raw: JsonValue) -> ComposableModule:
    return SCENE_MODULE_ADAPTER.validate_python(raw)


@dataclass(frozen=True, slots=True)
class JobWeight:
    total: int
    scenes: int

    def __post_init__(self) -> None:
        if self.total < 0 or self.scenes < 0:
            raise ValueError("a job weight must not be negative")

    @property
    def units_above_baseline(self) -> int:
        return max(self.total - self.scenes, 0)

    def with_missing(self, scenes: int) -> "JobWeight":
        return JobWeight(total=self.total + scenes, scenes=self.scenes + scenes)

    def capped(self, max_total: int) -> "JobWeight":
        return JobWeight(total=min(self.total, max(max_total, 0)), scenes=self.scenes)

    @property
    def timeout_scale(self) -> int:
        if self.scenes == 0:
            return 1
        return min(max(ceil(self.total / self.scenes), 1), MAX_TIMEOUT_SCALE)


def job_weight(
    modules: Sequence[ComposableModule],
    *,
    registry: LibraryRules | None = None,
    components: ComponentCatalog | None = None,
) -> JobWeight:
    if not any(isinstance(module, SceneModuleV2) for module in modules):
        return JobWeight(total=len(modules), scenes=len(modules))
    rules = registry if registry is not None else load_library_rules()
    catalog = components if components is not None else load_component_catalog()
    return JobWeight(total=sum(scene_weight(module, rules, catalog) for module in modules), scenes=len(modules))
