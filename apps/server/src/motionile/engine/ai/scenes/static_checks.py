from collections.abc import Collection, Sequence

from motionile.engine.ai.scenes.builder_checks import (
    ALLOWED_GLOBALS,
    FORBIDDEN_GLOBALS,
    FORBIDDEN_PROPERTIES,
    GUARDED_COMPUTED_OBJECTS,
    V1_POLICY,
    V2_FORBIDDEN_GLOBALS,
    V2_FORBIDDEN_PROPERTIES,
    BuilderPolicy,
    check_builder,
    runtime_asset_literals,
)
from motionile.engine.ai.scenes.css_scope import check_css
from motionile.engine.ai.scenes.js_analysis import parse_builder
from motionile.engine.ai.scenes.library_checks import library_rule_findings
from motionile.engine.ai.scenes.models import (
    MAX_ASSET_CHARS,
    MAX_ASSETS,
    MAX_BUILDER_CHARS,
    MAX_CSS_CHARS,
    MAX_MODULE_CHARS,
    ComposableModule,
    SceneBudgets,
    SceneModuleV2,
    StaticFinding,
    StaticFindingCode,
    declared_components,
    declared_libraries,
    module_chars,
)
from motionile.engine.ai.scenes.svg_assets import check_svg_asset
from motionile.engine.render.library_rules import ALWAYS_LOADED, LibraryRules, load_library_rules
from motionile.engine.render.runtime.component_props import describe_problems
from motionile.engine.render.runtime.components import ComponentCatalog, load_component_catalog

BASE_SCENE_WEIGHT = 1
SCOPED_BANNED_NAMES = frozenset(
    {
        "alea",
        "engine",
        "interval",
        "load",
        "loadAsync",
        "now",
        "play",
        "random",
        "restart",
        "resume",
        "shuffle",
        "start",
        "timeout",
        "timer",
        "transition",
        "trust",
        "update",
        "xr",
    }
)
MAX_REPORTED_PROBLEMS = 5


def too_large(message: str, detail: str) -> StaticFinding:
    return StaticFinding(code=StaticFindingCode.MODULE_TOO_LARGE, message=message, detail=detail)


def finding(code: StaticFindingCode, message: str, detail: str) -> StaticFinding:
    return StaticFinding(code=code, message=message, detail=detail)


def size_findings(module: ComposableModule) -> list[StaticFinding]:
    findings: list[StaticFinding] = []
    if len(module.builder) > MAX_BUILDER_CHARS:
        findings.append(
            too_large(f"The builder has {len(module.builder)} characters; the limit is {MAX_BUILDER_CHARS}", "builder")
        )
    if len(module.css) > MAX_CSS_CHARS:
        findings.append(too_large(f"The CSS has {len(module.css)} characters; the limit is {MAX_CSS_CHARS}", "css"))
    if len(module.assets) > MAX_ASSETS:
        findings.append(too_large(f"The module has {len(module.assets)} assets; the limit is {MAX_ASSETS}", "assets"))
    findings.extend(
        too_large(f"Asset `{asset.id}` has {len(asset.svg)} characters; the limit is {MAX_ASSET_CHARS}", asset.id)
        for asset in module.assets
        if len(asset.svg) > MAX_ASSET_CHARS
    )
    total = module_chars(module)
    if total > MAX_MODULE_CHARS:
        findings.append(too_large(f"The module has {total} characters; the limit is {MAX_MODULE_CHARS}", "module"))
    return findings


def builder_policy(module: SceneModuleV2, rules: LibraryRules, runtime_assets: Collection[str] | None) -> BuilderPolicy:
    declared = frozenset(module.libraries) | ALWAYS_LOADED
    declared_rules = rules.known(declared)
    exposed = frozenset(name for rule in declared_rules for name in rule.exposed_globals)
    banned: dict[str, str] = {}
    scoped: dict[str, tuple[str, frozenset[str]]] = {}
    for rule in sorted(declared_rules, key=lambda item: item.name):
        owners = rule.globals | rule.exposed_globals
        for name in sorted(rule.banned_apis):
            if name in SCOPED_BANNED_NAMES:
                library, known = scoped.get(name, (rule.name, frozenset[str]()))
                scoped[name] = (library, known | owners)
            else:
                banned.setdefault(name, rule.name)
    owners = {name: owner for name, owner in rules.global_owners().items() if name not in exposed}
    return BuilderPolicy(
        allowed_globals=ALLOWED_GLOBALS | exposed,
        forbidden_globals=FORBIDDEN_GLOBALS | V2_FORBIDDEN_GLOBALS,
        guarded_objects=GUARDED_COMPUTED_OBJECTS | exposed,
        forbidden_properties={**FORBIDDEN_PROPERTIES, **V2_FORBIDDEN_PROPERTIES},
        library_globals=owners,
        banned_apis=banned,
        scoped_bans=scoped,
        declared_libraries=declared,
        component_ids=frozenset(component.id for component in module.components),
        runtime_assets=runtime_assets,
        libraries_enabled=True,
    )


def library_findings(module: SceneModuleV2, rules: LibraryRules, budgets: SceneBudgets) -> list[StaticFinding]:
    findings = [
        finding(StaticFindingCode.LIBRARY_UNKNOWN, f"{name} is not a registry library", name)
        for name in module.libraries
        if rules.get(name) is None
    ]
    counted = [name for name in module.libraries if name not in ALWAYS_LOADED]
    if len(counted) > budgets.max_libraries_per_scene:
        findings.append(
            finding(
                StaticFindingCode.LIBRARY_BUDGET_EXCEEDED,
                f"The scene declares {len(counted)} libraries; the limit is {budgets.max_libraries_per_scene}",
                "libraries",
            )
        )
    if len(module.components) > budgets.max_components_per_scene:
        findings.append(
            finding(
                StaticFindingCode.LIBRARY_BUDGET_EXCEEDED,
                f"The scene uses {len(module.components)} components; the limit is {budgets.max_components_per_scene}",
                "components",
            )
        )
    return findings


def component_findings(module: SceneModuleV2, catalog: ComponentCatalog) -> list[StaticFinding]:
    findings: list[StaticFinding] = []
    declared = frozenset(module.libraries) | ALWAYS_LOADED
    for component in module.components:
        spec = catalog.get(component.name)
        if spec is None:
            findings.append(
                finding(
                    StaticFindingCode.COMPONENT_UNKNOWN,
                    f"Component {component.id} uses {component.name}, which is not in the component catalog",
                    component.id,
                )
            )
            continue
        missing = [library for library in spec.libraries if library not in declared]
        findings.extend(
            finding(
                StaticFindingCode.LIBRARY_UNDECLARED,
                f"Component {component.id} ({component.name}) needs the {library} library; add it to the libraries",
                library,
            )
            for library in missing
        )
        problems = spec.problems(component.props)
        if problems:
            findings.append(
                finding(
                    StaticFindingCode.COMPONENT_PROPS_INVALID,
                    f"Component {component.id} ({component.name}) has invalid props: "
                    f"{describe_problems(problems[:MAX_REPORTED_PROBLEMS])}",
                    component.id,
                )
            )
    return findings


def check_scene_module(  # noqa: PLR0913
    module: ComposableModule,
    *,
    available_assets: Collection[str] = (),
    registry: LibraryRules | None = None,
    components: ComponentCatalog | None = None,
    budgets: SceneBudgets | None = None,
    runtime_assets: Collection[str] | None = None,
) -> list[StaticFinding]:
    findings = size_findings(module)
    if isinstance(module, SceneModuleV2):
        rules = registry if registry is not None else load_library_rules()
        catalog = components if components is not None else load_component_catalog()
        limits = budgets if budgets is not None else SceneBudgets()
        findings.extend(library_findings(module, rules, limits))
        findings.extend(component_findings(module, catalog))
        policy = builder_policy(module, rules, runtime_assets)
    else:
        policy = V1_POLICY
    parsed = parse_builder(module.builder)
    findings.extend(check_builder(parsed, available_assets, policy))
    findings.extend(library_rule_findings(parsed, policy))
    findings.extend(check_css(module.css, module.scene_id))
    for asset in module.assets:
        findings.extend(check_svg_asset(asset))
    return findings


def scene_libraries(module: ComposableModule, catalog: ComponentCatalog) -> tuple[str, ...]:
    names = [*ALWAYS_LOADED, *declared_libraries(module)]
    for component in declared_components(module):
        spec = catalog.get(component.name)
        if spec is not None:
            names.extend(spec.libraries)
    return tuple(dict.fromkeys(sorted(names)))


def scene_weight(module: ComposableModule, rules: LibraryRules, catalog: ComponentCatalog) -> int:
    if not isinstance(module, SceneModuleV2):
        return BASE_SCENE_WEIGHT
    library_weight = rules.weight([*ALWAYS_LOADED, *module.libraries])
    component_weight = catalog.weight(component.name for component in module.components)
    return max(BASE_SCENE_WEIGHT, library_weight + component_weight)


def job_libraries(modules: Sequence[ComposableModule], catalog: ComponentCatalog) -> tuple[str, ...]:
    names = {name for module in modules for name in scene_libraries(module, catalog)}
    return tuple(sorted(names))


def check_job_budget(
    modules: Sequence[ComposableModule],
    *,
    registry: LibraryRules | None = None,
    components: ComponentCatalog | None = None,
    budgets: SceneBudgets | None = None,
) -> list[StaticFinding]:
    if not any(isinstance(module, SceneModuleV2) for module in modules):
        return []
    rules = registry if registry is not None else load_library_rules()
    catalog = components if components is not None else load_component_catalog()
    limits = budgets if budgets is not None else SceneBudgets()
    findings: list[StaticFinding] = []
    weight = sum(scene_weight(module, rules, catalog) for module in modules)
    if weight > limits.max_job_weight:
        findings.append(
            finding(
                StaticFindingCode.LIBRARY_BUDGET_EXCEEDED,
                f"The scenes weigh {weight} render-cost units; the limit for one video is {limits.max_job_weight}",
                "weight",
            )
        )
    loaded = [name for name in job_libraries(modules, catalog) if name not in ALWAYS_LOADED]
    size = rules.size(loaded)
    if size > limits.max_library_bytes:
        findings.append(
            finding(
                StaticFindingCode.LIBRARY_BUDGET_EXCEEDED,
                f"The libraries total {size} bytes; the limit for one video is {limits.max_library_bytes}",
                "bytes",
            )
        )
    return findings


def draws_on_canvas(module: ComposableModule, rules: LibraryRules, catalog: ComponentCatalog) -> bool:
    return isinstance(module, SceneModuleV2) and rules.draws_on_canvas(scene_libraries(module, catalog))


def canvas_scene_ids(
    modules: Sequence[ComposableModule],
    *,
    registry: LibraryRules | None = None,
    components: ComponentCatalog | None = None,
) -> tuple[str, ...]:
    if not any(isinstance(module, SceneModuleV2) for module in modules):
        return ()
    rules = registry if registry is not None else load_library_rules()
    catalog = components if components is not None else load_component_catalog()
    return tuple(module.scene_id for module in modules if draws_on_canvas(module, rules, catalog))


def runtime_asset_ids(
    modules: Sequence[ComposableModule], *, components: ComponentCatalog | None = None
) -> tuple[str, ...]:
    found: list[str] = []
    for module in modules:
        if not isinstance(module, SceneModuleV2):
            continue
        catalog = components if components is not None else load_component_catalog()
        found.extend(runtime_asset_literals(parse_builder(module.builder)))
        for component in module.components:
            spec = catalog.get(component.name)
            if spec is None:
                continue
            found.extend(value for name in spec.asset_props if isinstance(value := component.props.get(name), str))
    return tuple(dict.fromkeys(found))
