from typing import Any

import pytest
from pydantic import JsonValue, TypeAdapter, ValidationError
from tests.library_support import fixture_catalog, fixture_rules

from motionile.engine.ai.scenes.models import (
    MAX_MODULE_CHARS,
    AnySceneModule,
    ComponentUse,
    SceneBudgets,
    SceneModule,
    SceneModuleV2,
    StaticFinding,
    StaticFindingCode,
)
from motionile.engine.ai.scenes.static_checks import (
    canvas_scene_ids,
    check_job_budget,
    check_scene_module,
    job_libraries,
    runtime_asset_ids,
    scene_weight,
)

MODULES = TypeAdapter[SceneModule | SceneModuleV2](AnySceneModule)
TIMELINE = "ctx.timeline.set(ctx.root, { opacity: 1 }, 0);"


def v2(
    builder: str = TIMELINE,
    *,
    libraries: list[str] | None = None,
    components: list[dict[str, Any]] | None = None,
    scene_id: str = "intro",
) -> SceneModuleV2:
    return SceneModuleV2.model_validate(
        {
            "version": 2,
            "sceneId": scene_id,
            "builder": builder,
            "libraries": libraries or [],
            "components": components or [],
        }
    )


def check(module: SceneModule | SceneModuleV2, **options: Any) -> list[StaticFinding]:
    return check_scene_module(module, registry=fixture_rules(), components=fixture_catalog(), **options)


def codes(findings: list[StaticFinding]) -> set[StaticFindingCode]:
    return {finding.code for finding in findings}


def test_the_discriminator_keeps_scene_module_v1_and_adds_v2() -> None:
    first = MODULES.validate_python({"version": 1, "sceneId": "intro", "builder": TIMELINE})
    second = MODULES.validate_python({"version": 2, "sceneId": "intro", "builder": TIMELINE, "libraries": ["d3"]})

    assert isinstance(first, SceneModule)
    assert isinstance(second, SceneModuleV2)
    assert second.libraries == ["d3"]
    assert second.root_class == "mo-s-intro"


def test_v2_declarations_must_be_unique_and_known() -> None:
    with pytest.raises(ValidationError, match="libraries must be unique"):
        v2(libraries=["d3", "d3"])
    with pytest.raises(ValidationError):
        v2(libraries=["jquery"])
    with pytest.raises(ValidationError, match="component IDs must be unique"):
        v2(components=[{"id": "a", "name": "barChart"}, {"id": "a", "name": "barChart"}])
    with pytest.raises(ValidationError):
        v2(components=[{"id": "Bad ID", "name": "barChart"}])


def test_component_props_keep_their_whitespace_and_are_bounded() -> None:
    use = ComponentUse(id="code", name="codeBlock", props={"code": "  indented\n"})

    assert use.props == {"code": "  indented\n"}
    with pytest.raises(ValidationError, match="component props"):
        ComponentUse(id="code", name="codeBlock", props={"code": "x" * 20_001})
    huge: JsonValue = "y" * (MAX_MODULE_CHARS // 6)
    with pytest.raises(ValidationError, match="at most"):
        v2(components=[{"id": f"c{index}", "name": "barChart", "props": {"t": huge}} for index in range(6)])


def test_a_clean_v2_module_passes() -> None:
    module = v2(
        "const c = ctx.use('chart');\n"
        "const x = d3.scaleLinear().domain([0, 1]).range([0, ctx.stage.width]);\n"
        "ctx.timeline.to(c.element, { x: x(0.5), duration: 1 }, 0);\n"
        "const r = ctx.random(7);\n"
        "ctx.timeline.set(ctx.root, { opacity: r() }, 0);",
        libraries=["d3"],
        components=[{"id": "chart", "name": "barChart", "props": {"bars": [{"label": "A", "value": 1}]}}],
    )

    assert check(module) == []


def test_library_globals_need_a_declaration() -> None:
    findings = check(v2("const scene = new THREE.Scene();"))

    assert codes(findings) == {StaticFindingCode.LIBRARY_UNDECLARED}
    assert findings[0].detail == "THREE"


def test_hidden_library_globals_are_not_exposed_even_when_declared() -> None:
    findings = check(v2("lottie.loadAnimation({});", libraries=["lottie"]))

    assert codes(findings) == {StaticFindingCode.BUILDER_FORBIDDEN_SYNTAX}
    assert "not exposed" in findings[0].message


def test_banned_apis_of_declared_libraries_are_refused() -> None:
    findings = check(
        v2(
            "const clock = new THREE.Clock();\nconst { Timer } = THREE;\nconst s = THREE['setAnimationLoop'];",
            libraries=["three"],
        )
    )

    assert codes(findings) == {StaticFindingCode.LIBRARY_BANNED_API}
    assert {finding.detail for finding in findings} == {"Clock", "Timer", "setAnimationLoop"}


def test_banned_apis_of_other_libraries_do_not_apply() -> None:
    assert check(v2("const t = { timer: 1 }; ctx.timeline.set(ctx.root, { x: t.timer }, 0);")) == []


def test_helpers_need_their_library() -> None:
    findings = check(v2("ctx.three({}, () => {});\nctx.canvas(() => {});\nctx.noise(3);"))

    assert codes(findings) == {StaticFindingCode.LIBRARY_UNDECLARED}
    assert {finding.detail for finding in findings} == {"three", "canvas2d", "noise"}
    assert check(v2("ctx.three({}, () => {});", libraries=["three"])) == []


def test_library_lookup_and_component_mounts_take_declared_literals() -> None:
    findings = check(
        v2(
            "const name = 'd3';\nctx.library(name);\nctx.library('three');\nctx.use('nope');\nctx.use(name);",
            libraries=["d3"],
        )
    )

    assert {(finding.code, finding.detail) for finding in findings} == {
        (StaticFindingCode.BUILDER_FORBIDDEN_SYNTAX, "library"),
        (StaticFindingCode.LIBRARY_UNDECLARED, "three"),
        (StaticFindingCode.COMPONENT_UNKNOWN, "nope"),
        (StaticFindingCode.BUILDER_FORBIDDEN_SYNTAX, "use"),
    }


def test_runtime_assets_are_checked_against_the_curated_catalog() -> None:
    builder = "ctx.lottie('rocket');\nctx.lottie('ghost');\nconst id = 'x';\nctx.lottie(id);"
    findings = check(v2(builder, libraries=["lottie"]), runtime_assets={"rocket"})

    assert {(finding.code, finding.detail) for finding in findings} == {
        (StaticFindingCode.ASSET_UNKNOWN, "ghost"),
        (StaticFindingCode.ASSET_REFERENCE, "lottie"),
    }


def test_v2_forbids_offscreen_drawing_and_direct_contexts() -> None:
    findings = check(
        v2(
            "const canvas = document.createElement('canvas');\n"
            "canvas.transferControlToOffscreen();\n"
            "canvas.getContext('webgl');\n"
            "const worker = new OffscreenCanvas(1, 1);"
        )
    )

    assert codes(findings) == {StaticFindingCode.BUILDER_FORBIDDEN_SYNTAX}
    assert {finding.detail for finding in findings} == {"transferControlToOffscreen", "getContext", "OffscreenCanvas"}


def test_math_random_stays_forbidden_and_only_ctx_random_is_allowed() -> None:
    findings = check(v2("const a = Math.random();\nconst b = ctx.random(1)();\nconst { random } = ctx;"))

    assert [finding.detail for finding in findings] == ["random", "random"]
    assert [finding.line for finding in findings] == [1, 3]


def test_v1_modules_are_checked_exactly_as_before() -> None:
    v1 = SceneModule(scene_id="intro", builder="canvas.getContext('2d');\nctx.random(1);\nTHREE.Scene();")

    assert {(finding.code, finding.detail) for finding in check(v1)} == {
        (StaticFindingCode.BUILDER_IDENTIFIER, "canvas"),
        (StaticFindingCode.BUILDER_FORBIDDEN_SYNTAX, "random"),
        (StaticFindingCode.BUILDER_IDENTIFIER, "THREE"),
    }


def test_component_problems_are_reported() -> None:
    findings = check(
        v2(
            libraries=["d3"],
            components=[
                {"id": "chart", "name": "barChart", "props": {"bars": []}},
                {"id": "earth", "name": "globe3D"},
                {"id": "mystery", "name": "pieChart"},
                {"id": "code", "name": "codeBlock", "props": {"code": "x", "language": "py", "highlighted": []}},
            ],
        )
    )

    assert {(finding.code, finding.detail) for finding in findings} == {
        (StaticFindingCode.COMPONENT_PROPS_INVALID, "chart"),
        (StaticFindingCode.LIBRARY_UNDECLARED, "three"),
        (StaticFindingCode.COMPONENT_UNKNOWN, "mystery"),
        (StaticFindingCode.COMPONENT_PROPS_INVALID, "code"),
    }


def test_scene_budgets_are_enforced() -> None:
    module = v2(libraries=["gsap", "d3", "three", "katex"])

    findings = check(module, budgets=SceneBudgets(max_libraries_per_scene=2))

    assert [(finding.code, finding.detail) for finding in findings] == [
        (StaticFindingCode.LIBRARY_BUDGET_EXCEEDED, "libraries")
    ]
    assert check(module, budgets=SceneBudgets(max_libraries_per_scene=3)) == []
    over = check(v2(), budgets=SceneBudgets(max_components_per_scene=0))
    assert over == []
    crowded = v2(
        libraries=["d3"],
        components=[{"id": "chart", "name": "barChart", "props": {"bars": [{"label": "A", "value": 1}]}}],
    )
    assert [finding.detail for finding in check(crowded, budgets=SceneBudgets(max_components_per_scene=0))] == [
        "components"
    ]


def test_registry_names_that_are_missing_are_unknown() -> None:
    rules = fixture_rules()
    trimmed = type(rules)(rules={name: rule for name, rule in rules.rules.items() if name != "katex"})

    findings = check_scene_module(v2(libraries=["katex"]), registry=trimmed, components=fixture_catalog())

    assert [(finding.code, finding.detail) for finding in findings] == [(StaticFindingCode.LIBRARY_UNKNOWN, "katex")]


def test_scene_weight_counts_libraries_and_components() -> None:
    rules = fixture_rules()
    catalog = fixture_catalog()

    assert scene_weight(SceneModule(scene_id="a", builder=TIMELINE), rules, catalog) == 1
    assert scene_weight(v2(libraries=["three"]), rules, catalog) == 7
    assert scene_weight(v2(libraries=["three"], components=[{"id": "g", "name": "globe3D"}]), rules, catalog) == 9


def test_job_budget_counts_weight_and_library_bytes() -> None:
    rules = fixture_rules()
    catalog = fixture_catalog()
    modules = [v2(libraries=["three"], scene_id=f"s{index}") for index in range(3)]

    assert job_libraries(modules, catalog) == ("gsap", "three")
    assert check_job_budget(modules, registry=rules, components=catalog) == []
    heavy = check_job_budget(modules, registry=rules, components=catalog, budgets=SceneBudgets(max_job_weight=20))
    assert [finding.detail for finding in heavy] == ["weight"]
    big = check_job_budget(
        [v2(libraries=["pixi", "three"])], registry=rules, components=catalog, budgets=SceneBudgets()
    )
    assert [finding.detail for finding in big] == ["bytes"]


def test_job_budget_ignores_compositions_without_v2_modules() -> None:
    modules = [SceneModule(scene_id=f"s{index}", builder=TIMELINE) for index in range(100)]

    assert check_job_budget(modules, registry=fixture_rules(), components=fixture_catalog()) == []


def test_budgets_reject_impossible_values() -> None:
    with pytest.raises(ValueError, match="must not be negative"):
        SceneBudgets(max_libraries_per_scene=-1)
    with pytest.raises(ValueError, match="must be positive"):
        SceneBudgets(max_job_weight=0)


def test_canvas_scenes_are_the_ones_whose_libraries_draw_on_a_canvas() -> None:
    modules = [
        SceneModule(scene_id="plain", builder=TIMELINE),
        v2(scene_id="chart", libraries=["d3"]),
        v2(scene_id="globe", components=[{"id": "g", "name": "globe3D"}]),
        v2(scene_id="sketch", libraries=["canvas2d"]),
        v2(scene_id="icon", libraries=["lottie"]),
    ]

    assert canvas_scene_ids(modules, registry=fixture_rules(), components=fixture_catalog()) == ("globe", "sketch")
    assert canvas_scene_ids(modules[:1]) == ()


def test_runtime_asset_ids_come_from_lottie_literals_and_asset_props() -> None:
    modules = [
        SceneModule(scene_id="plain", builder="ctx.lottie('ignored');"),
        v2(
            "ctx.lottie('rocket');\nconst id = 'x';\nctx.lottie(id);\nctx.lottie('rocket');",
            scene_id="a",
            libraries=["lottie"],
            components=[
                {"id": "icon", "name": "lottieIcon", "props": {"assetId": "check-mark"}},
                {"id": "other", "name": "unknownThing", "props": {"assetId": "skipped"}},
            ],
        ),
        v2("ctx.lottie(", scene_id="broken", libraries=["lottie"]),
    ]

    assert runtime_asset_ids(modules, components=fixture_catalog()) == ("rocket", "check-mark")
