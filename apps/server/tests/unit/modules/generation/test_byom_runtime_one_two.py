from typing import Any
from uuid import UUID

from tests.scene_support import load_scene_fixture
from tests.unit.modules.generation.support import Harness, valid_storyboard

from motionile.engine.ai.job_options import JobStatus
from motionile.engine.ai.scenes.fallback import fallback_module
from motionile.engine.ai.scenes.models import ComposableModule, SceneModuleV2
from motionile.engine.ai.storyboard import Storyboard
from motionile.modules.generation import (
    CustomQuoteOptions,
    CustomQuoteRequest,
    CustomRenderOptions,
    CustomRenderRequest,
    SceneValidationRequest,
)

FUNDS = 1_000
CUSTOM_ESTIMATE = 10 + 60
SURCHARGED_ESTIMATE = 123
ALL_THREE_ESTIMATE = 280
CAPPED_REPAIR_ESTIMATE = 105 + 53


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


def surcharged_request(storyboard: Storyboard, modules: list[ComposableModule], *, auto_repair: bool = False) -> Any:
    return CustomRenderRequest(
        storyboard=storyboard, scenes=modules, options=CustomRenderOptions(auto_repair=auto_repair)
    )


async def quote_of(harness: Harness, modules: list[ComposableModule], *, auto_repair: bool = False) -> int:
    request = CustomQuoteRequest(
        kind="custom",
        options=CustomQuoteOptions(duration_seconds=60, aspects=["16:9"], auto_repair=auto_repair),
        scenes=modules,
    )
    return (await harness.service.quote(harness.session, harness.user_id, request)).credits


async def submitted(harness: Harness, request: CustomRenderRequest) -> UUID:
    view = await harness.service.create_custom_job(
        harness.transaction, harness.user_id, request, idempotency_key=harness.key(), max_credits=FUNDS
    )
    harness.world.jobs[view.id].status = JobStatus.RENDERING.value
    return view.id


def fall_back(harness: Harness, job_id: UUID, scene_ids: set[str]) -> None:
    board = next(row for row in harness.world.storyboards if row.job_id == job_id)
    for scene in harness.world.scenes:
        if scene.storyboard_id == board.id and scene.scene_key in scene_ids:
            scene.module = fallback_module(scene.scene_key).model_dump(mode="json", by_alias=True)
            scene.is_fallback = True


async def test_the_custom_quote_shows_what_the_render_reserves_and_settles_on_mixed_scenes(harness: Harness) -> None:
    harness.reader.values["charging.library_weight_percent"] = 50
    await harness.fund(FUNDS)
    storyboard = valid_storyboard()
    modules = modules_for(storyboard, three_on=storyboard.scenes[1].id)

    quoted = await quote_of(harness, modules)
    job_id = await submitted(harness, surcharged_request(storyboard, modules))

    assert quoted == harness.world.jobs[job_id].credits_reserved == SURCHARGED_ESTIMATE
    assert quoted > await quote_of(harness, [])
    assert await harness.service.complete_job(harness.session, job_id, 60_000) == SURCHARGED_ESTIMATE


async def test_fallback_scenes_still_count_at_settlement_and_weigh_one(harness: Harness) -> None:
    harness.reader.values["charging.library_weight_percent"] = 50
    await harness.fund(FUNDS)
    storyboard = valid_storyboard()
    modules: list[ComposableModule] = [v2_module(scene.id, ["three"]) for scene in storyboard.scenes]
    job_id = await submitted(harness, surcharged_request(storyboard, modules))
    fall_back(harness, job_id, {scene.id for scene in storyboard.scenes[1:]})

    charged = await harness.service.complete_job(harness.session, job_id, 60_000)

    assert harness.world.jobs[job_id].credits_reserved == ALL_THREE_ESTIMATE
    assert charged == SURCHARGED_ESTIMATE


async def test_an_over_budget_auto_repair_submission_is_priced_at_the_weight_budget(harness: Harness) -> None:
    harness.reader.values["charging.library_weight_percent"] = 50
    harness.reader.values["render.max_job_weight"] = 8
    await harness.fund(FUNDS)
    storyboard = valid_storyboard()
    modules: list[ComposableModule] = [v2_module(scene.id, ["three"]) for scene in storyboard.scenes]

    quoted = await quote_of(harness, modules, auto_repair=True)
    job_id = await submitted(harness, surcharged_request(storyboard, modules, auto_repair=True))

    assert quoted == harness.world.jobs[job_id].credits_reserved == CAPPED_REPAIR_ESTIMATE
