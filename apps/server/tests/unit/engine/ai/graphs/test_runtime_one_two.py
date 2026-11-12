from collections.abc import Sequence
from dataclasses import replace

from tests.unit.engine.ai.graphs.support import Harness, build_harness, plain

from motionile.engine.ai.graphs.deps import PipelineConfig
from motionile.engine.ai.graphs.run import RunOutcome
from motionile.engine.ai.llm.fake import FakeScript
from motionile.engine.ai.llm.models import LlmCall, LlmTask
from motionile.engine.ai.ports import RuntimeAssetEntry
from motionile.engine.ai.scenes.models import SceneBudgets, SceneModule, SceneModuleV2

SCENE_IDS = ("hook", "example", "recap")
LIBRARY_SCENE = "example"
CURATED = (
    RuntimeAssetEntry("icon-check", "lottie", ("check", "success"), "A green check that draws itself.", "CC0-1.0"),
    RuntimeAssetEntry("device-phone", "gltf", ("phone",), "A generic smartphone model.", "CC0-1.0"),
)


class StaticCuratedAssets:
    def __init__(self, entries: Sequence[RuntimeAssetEntry]) -> None:
        self.entries = tuple(entries)
        self.calls = 0

    async def enabled(self) -> Sequence[RuntimeAssetEntry]:
        self.calls += 1
        return self.entries


def one_two_config(*, review: bool = True, budgets: SceneBudgets | None = None) -> PipelineConfig:
    return PipelineConfig(
        render_poll_seconds=0.001,
        visual_review_enabled=review,
        runtime_one_two=True,
        budgets=budgets or SceneBudgets(),
    )


def with_assets(harness: Harness, catalog: StaticCuratedAssets) -> Harness:
    harness.deps = replace(harness.deps, runtime_assets=catalog)
    return harness


def scene_calls(harness: Harness) -> list[LlmCall]:
    return [*harness.llm.calls_of(LlmTask.SCENE), *harness.llm.calls_of(LlmTask.REPAIR)]


def context_of(call: LlmCall) -> str:
    return plain(str(call.user_blocks[0]))


async def test_runtime_one_two_stores_scene_module_v2_for_every_generated_scene() -> None:
    harness = build_harness(config=one_two_config())

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    modules = [record.module for record in await harness.store.scenes(harness.job_id)]
    assert modules
    assert all(isinstance(module, SceneModuleV2) for module in modules)


async def test_runtime_one_two_scene_calls_carry_the_one_two_reference_and_the_selection_guide() -> None:
    harness = build_harness(config=one_two_config())

    await harness.run()

    calls = scene_calls(harness)
    assert calls
    for call in calls:
        prompt, guide, *_ = call.system_blocks
        assert "## runtime@1.2 reference" in prompt
        assert "@runtime-libraries" not in prompt
        assert guide.startswith("# Skill: Library selection\n")


async def test_runtime_one_two_context_states_the_budgets_and_the_curated_assets() -> None:
    catalog = StaticCuratedAssets(CURATED)
    budgets = SceneBudgets(max_libraries_per_scene=2, max_job_weight=30)
    harness = with_assets(build_harness(config=one_two_config(budgets=budgets)), catalog)

    await harness.run()

    context = context_of(harness.llm.calls_of(LlmTask.SCENE)[0])
    assert "runtimeVersion: 1.2" in context
    assert "maxLibrariesPerScene: 2" in context
    assert "maxComponentsPerScene: 6" in context
    assert "sceneWeightBudget: 12" in context
    assert "  - icon-check lottie check,success: A green check that draws itself. (CC0-1.0)" in context
    assert "  - device-phone gltf phone: A generic smartphone model. (CC0-1.0)" in context
    assert catalog.calls >= 1


async def test_runtime_one_stays_on_scene_module_v1_without_the_selection_guide() -> None:
    catalog = StaticCuratedAssets(CURATED)
    harness = with_assets(build_harness(), catalog)

    await harness.run()

    modules = [record.module for record in await harness.store.scenes(harness.job_id)]
    assert all(isinstance(module, SceneModule) for module in modules)
    for call in scene_calls(harness):
        assert "## runtime@1.2 reference" not in call.system_blocks[0]
        assert not any(block.startswith("# Skill: Library selection") for block in call.system_blocks)
        assert "runtimeVersion: 1.2" not in context_of(call)
    assert catalog.calls == 0


async def test_a_curated_slug_outside_the_catalog_is_sent_back_for_repair() -> None:
    script = FakeScript.for_scene(LIBRARY_SCENE, ["library-icon", "default"])
    harness = with_assets(build_harness(config=one_two_config(), script=script), StaticCuratedAssets(()))

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    (repair,) = [call for call in harness.llm.calls_of(LlmTask.REPAIR) if "asset_unknown" in str(call.user_blocks)]
    assert "icon-check" in str(repair.user_blocks)


async def test_a_curated_slug_in_the_catalog_passes_the_static_checks() -> None:
    script = FakeScript.for_scene(LIBRARY_SCENE, ["library-icon"])
    harness = with_assets(build_harness(config=one_two_config(), script=script), StaticCuratedAssets(CURATED))

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.tasks[LlmTask.REPAIR] == 0
    stored = {record.scene_id: record.module for record in await harness.store.scenes(harness.job_id)}
    module = stored[LIBRARY_SCENE]
    assert isinstance(module, SceneModuleV2)
    assert module.libraries == ["lottie"]


async def test_a_canvas_scene_is_reviewed_even_when_the_review_is_switched_off() -> None:
    script = FakeScript.for_scene(LIBRARY_SCENE, ["library-3d"])
    harness = build_harness(config=one_two_config(review=False), script=script)

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    reviews = harness.llm.calls_of(LlmTask.VISION_REVIEW)
    assert len(reviews) == 1
    assert f"sceneId: {LIBRARY_SCENE}" in plain(str(reviews[0].user_blocks[0]))
    assert harness.store.stage_names.count("visual_review") == 1


async def test_without_canvas_scenes_a_switched_off_review_still_never_runs() -> None:
    harness = build_harness(config=one_two_config(review=False))

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.tasks[LlmTask.VISION_REVIEW] == 0
    assert "visual_review" not in harness.store.stage_names


async def test_a_job_over_its_weight_budget_repairs_its_heaviest_scene() -> None:
    script = FakeScript.for_scene(LIBRARY_SCENE, ["library-3d", "default"])
    harness = build_harness(config=one_two_config(budgets=SceneBudgets(max_job_weight=4)), script=script)

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    repairs = harness.llm.calls_of(LlmTask.REPAIR)
    assert repairs
    assert all(call.metadata["sceneId"] == LIBRARY_SCENE for call in repairs)
    assert "library_budget_exceeded" in str(repairs[0].user_blocks)
