import pytest
from pydantic import JsonValue, ValidationError

from motionile.engine.ai.nodes.blocks import (
    MAX_RUNTIME_ASSET_LINES,
    LibraryBrief,
    module_block,
    module_text,
    runtime_asset_line,
)
from motionile.engine.ai.ports import RuntimeAssetEntry
from motionile.engine.ai.prompts.delimit import DataBoundary
from motionile.engine.ai.scenes.literals import scene_literals
from motionile.engine.ai.scenes.models import ComponentUse, SceneBudgets, SceneModule, SceneModuleV2
from motionile.engine.ai.scenes.versions import MAX_TIMEOUT_SCALE, JobWeight, job_weight, parse_scene_module

BUILDER = "ctx.timeline.to(ctx.root, { opacity: 1 }, 0);"


def v2(scene_id: str, libraries: list[str], components: list[ComponentUse] | None = None) -> SceneModuleV2:
    return SceneModuleV2.model_validate(
        {"sceneId": scene_id, "builder": BUILDER, "libraries": libraries, "components": components or []}
    )


def test_a_stored_or_submitted_module_without_a_version_is_scene_module_v1() -> None:
    module = parse_scene_module({"sceneId": "intro", "builder": BUILDER})

    assert isinstance(module, SceneModule)


def test_a_module_with_version_two_is_scene_module_v2() -> None:
    module = parse_scene_module({"version": 2, "sceneId": "intro", "builder": BUILDER, "libraries": ["d3"]})

    assert isinstance(module, SceneModuleV2)
    assert module.libraries == ["d3"]


@pytest.mark.parametrize("version", [3, "2", None])
def test_an_unknown_version_is_refused(version: JsonValue) -> None:
    with pytest.raises(ValidationError):
        parse_scene_module({"version": version, "sceneId": "intro", "builder": BUILDER})


def test_scene_module_v1_jobs_weigh_one_per_scene_and_keep_the_timeout() -> None:
    weight = job_weight([SceneModule(scene_id="a", builder=BUILDER), SceneModule(scene_id="b", builder=BUILDER)])

    assert weight == JobWeight(total=2, scenes=2)
    assert weight.units_above_baseline == 0
    assert weight.timeout_scale == 1


def test_a_three_scene_raises_the_weight_and_the_timeout_scale() -> None:
    weight = job_weight([v2("a", ["three"]), SceneModule(scene_id="b", builder=BUILDER)])

    assert weight == JobWeight(total=8, scenes=2)
    assert weight.units_above_baseline == 6
    assert weight.timeout_scale == 4


def test_the_timeout_scale_is_capped() -> None:
    assert JobWeight(total=1000, scenes=1).timeout_scale == MAX_TIMEOUT_SCALE
    assert JobWeight(total=0, scenes=0).timeout_scale == 1
    with pytest.raises(ValueError, match="negative"):
        JobWeight(total=-1, scenes=1)


def test_the_scene_weight_budget_admits_one_heavy_scene_and_never_exceeds_the_job() -> None:
    brief = LibraryBrief(budgets=SceneBudgets(max_job_weight=60))

    assert brief.scene_weight_budget(10) == 12
    assert brief.scene_weight_budget(2) == 30
    assert LibraryBrief(budgets=SceneBudgets(max_job_weight=5)).scene_weight_budget(3) == 3
    assert LibraryBrief(budgets=SceneBudgets(max_job_weight=1)).scene_weight_budget(4) == 1


def test_a_curated_asset_line_is_compact_and_bounded() -> None:
    entry = RuntimeAssetEntry("icon-check", "lottie", (), "  A check\nthat draws itself. " * 20, "CC0-1.0")

    line = runtime_asset_line(entry)

    assert line.startswith("icon-check lottie none: A check that draws itself.")
    assert line.endswith("(CC0-1.0)")
    assert "\n" not in line
    assert MAX_RUNTIME_ASSET_LINES == 40


def test_a_v2_previous_attempt_carries_its_libraries_and_components() -> None:
    component = ComponentUse(id="sales", name="barChart", props={"title": "Sales by region"})
    module = v2("intro", ["d3"], [component])

    block = module_block(module, DataBoundary.new())
    v1_block = module_block(SceneModule(scene_id="intro", builder=BUILDER), DataBoundary.new())

    assert '"libraries":["d3"]' in block
    assert '"components":[{"id":"sales","name":"barChart","props":{"title":"Sales by region"}}]' in block
    assert '"libraries"' not in v1_block


def test_component_props_are_scanned_and_checked_as_on_screen_text() -> None:
    component = ComponentUse(id="quote", name="quote", props={"text": "Ship small", "lines": [{"label": "Daily"}]})
    module = v2("intro", [], [component])

    assert "Ship small" in module_text(module)
    literals = scene_literals(module)
    assert "Ship small" in literals
    assert "Daily" in literals


def test_a_weight_is_capped_at_the_budget_and_missing_scenes_weigh_one() -> None:
    weight = JobWeight(total=28, scenes=4)

    assert weight.capped(8) == JobWeight(total=8, scenes=4)
    assert weight.capped(60) == weight
    assert JobWeight(total=7, scenes=1).with_missing(3) == JobWeight(total=10, scenes=4)
