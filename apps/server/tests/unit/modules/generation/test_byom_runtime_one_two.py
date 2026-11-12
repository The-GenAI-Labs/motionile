from typing import Any

from tests.scene_support import load_scene_fixture
from tests.unit.modules.generation.support import Harness, valid_storyboard

from motionile.engine.ai.job_options import JobStatus
from motionile.engine.ai.scenes.models import ComposableModule, SceneModuleV2
from motionile.engine.ai.storyboard import Storyboard
from motionile.modules.generation import CustomRenderOptions, CustomRenderRequest, SceneValidationRequest

FUNDS = 1_000
CUSTOM_ESTIMATE = 10 + 60


def v2_module(scene_id: str, libraries: list[str] | None = None) -> SceneModuleV2:
    base = load_scene_fixture("default", scene_id)
    return SceneModuleV2.model_validate(
        {"sceneId": scene_id, "builder": base.builder, "css": base.css, "libraries": libraries or []}
    )


def modules_for(storyboard: Storyboard, three_on: str | None = None) -> list[ComposableModule]:
    return [
        v2_module(scene.id, ["three"] if scene.id == three_on else [])
        if index == 0 or scene.id == three_on
        else load_scene_fixture("default", scene.id)
        for index, scene in enumerate(storyboard.scenes)
    ]


async def validate(harness: Harness, modules: list[ComposableModule], storyboard: Storyboard) -> Any:
    return await harness.service.validate_scenes(
        harness.transaction, harness.user_id, SceneValidationRequest(storyboard=storyboard, scenes=modules)
    )


async def test_a_scene_module_v2_submission_is_composed_with_runtime_one_two(harness: Harness) -> None:
    storyboard = valid_storyboard()

    report = await validate(harness, modules_for(storyboard), storyboard)

    assert report.valid
    (_, request) = harness.preflight.calls[0]
    assert "https://runtime.motionile.local/v1.2/motionile.js" in request.html
    assert "/v1.2/libraries/gsap@" in request.html


async def test_scene_module_v2_is_refused_while_runtime_one_two_is_switched_off(harness: Harness) -> None:
    harness.reader.values["render.runtime_1_2_enabled"] = False
    storyboard = valid_storyboard()

    report = await validate(harness, modules_for(storyboard), storyboard)

    assert not report.valid
    assert report.sandbox.outcome == "not_run"
    assert [(error.path, error.code) for error in report.errors] == [("scenes.0", "runtime_unavailable")]
    assert harness.preflight.calls == []


async def test_the_platform_budgets_apply_to_submitted_scenes(harness: Harness) -> None:
    harness.reader.values["render.max_job_weight"] = 4
    storyboard = valid_storyboard()
    heavy = storyboard.scenes[1].id

    report = await validate(harness, modules_for(storyboard, three_on=heavy), storyboard)

    assert not report.valid
    scene = next(item for item in report.scenes if item.scene_id == heavy)
    assert "library_budget_exceeded" in {issue.code for issue in scene.issues}
    assert harness.preflight.calls == []


async def test_a_library_surcharge_raises_the_custom_estimate_and_the_charge_follows_the_stored_scenes(
    harness: Harness,
) -> None:
    harness.reader.values["charging.library_weight_percent"] = 50
    await harness.fund(FUNDS)
    storyboard = valid_storyboard()
    request = CustomRenderRequest(
        storyboard=storyboard,
        scenes=modules_for(storyboard, three_on=storyboard.scenes[1].id),
        options=CustomRenderOptions(),
    )

    view = await harness.service.create_custom_job(
        harness.transaction, harness.user_id, request, idempotency_key=harness.key(), max_credits=FUNDS
    )

    reserved = harness.world.jobs[view.id].credits_reserved
    assert reserved > CUSTOM_ESTIMATE
    harness.world.jobs[view.id].status = JobStatus.RENDERING.value
    charged = await harness.service.complete_job(harness.session, view.id, 60_000)
    assert charged is not None
    assert CUSTOM_ESTIMATE < charged <= reserved
