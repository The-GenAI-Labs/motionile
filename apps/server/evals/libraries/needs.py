from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from evals.library_datasets import PLAIN_NEED, Need
from motionile.engine.ai.scenes.models import (
    ComposableModule,
    SceneBudgets,
    StaticFindingCode,
    declared_components,
)
from motionile.engine.ai.scenes.static_checks import check_job_budget, check_scene_module, scene_libraries
from motionile.engine.render.library_rules import ALWAYS_LOADED
from motionile.engine.render.runtime.components import ComponentCatalog


@dataclass(frozen=True, slots=True)
class Suitable:
    libraries: frozenset[str]
    components: frozenset[str] = frozenset()


SUITABLE: Final[Mapping[Need, Suitable]] = {
    "three-d": Suitable(
        frozenset({"three"}),
        frozenset({"deviceMockup3D", "globe3D", "text3D", "particles3D", "isometricStack"}),
    ),
    "chart": Suitable(
        frozenset({"d3"}),
        frozenset({"barChart", "lineChart", "donutChart", "graphPlot", "table", "counter"}),
    ),
    "equation": Suitable(frozenset({"katex"}), frozenset({"equation"})),
    "icon": Suitable(frozenset({"lottie"}), frozenset({"lottieIcon"})),
    "particles": Suitable(frozenset({"pixi"}), frozenset({"particles3D"})),
    "sketch": Suitable(frozenset({"rough"}), frozenset({"sketchify"})),
    "pattern": Suitable(frozenset({"canvas2d", "noise"})),
}


def extra_libraries(module: ComposableModule, catalog: ComponentCatalog) -> frozenset[str]:
    return frozenset(name for name in scene_libraries(module, catalog) if name not in ALWAYS_LOADED)


def component_names(module: ComposableModule) -> frozenset[str]:
    return frozenset(component.name for component in declared_components(module))


def selection_matches(need: Need, module: ComposableModule | None, catalog: ComponentCatalog) -> bool:
    if module is None:
        return False
    libraries = extra_libraries(module, catalog)
    if need == PLAIN_NEED:
        return not libraries
    suitable = SUITABLE[need]
    return bool(libraries & suitable.libraries) or bool(component_names(module) & suitable.components)


def budget_violations(
    modules: Sequence[ComposableModule],
    *,
    catalog: ComponentCatalog,
    budgets: SceneBudgets,
    runtime_assets: Sequence[str],
) -> int:
    scene_findings = [
        finding
        for module in modules
        for finding in check_scene_module(module, components=catalog, budgets=budgets, runtime_assets=runtime_assets)
        if finding.code is StaticFindingCode.LIBRARY_BUDGET_EXCEEDED
    ]
    return len(scene_findings) + len(check_job_budget(modules, components=catalog, budgets=budgets))
