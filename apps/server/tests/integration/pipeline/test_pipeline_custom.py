from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from tests.integration.pipeline.support import PipelineEnv
from tests.scene_support import load_scene_fixture
from tests.unit.modules.generation.support import storyboard_content

from motionile.core.ids import new_id
from motionile.engine.ai.storyboard import Storyboard
from motionile.modules.generation import CustomRenderOptions, CustomRenderRequest, SubmissionInvalidError

pytestmark = pytest.mark.slow

FUNDS = 1_000
SCENE_MS = 7_500


def short_storyboard() -> Storyboard:
    content = storyboard_content(targetDurationMs=4 * SCENE_MS)
    for scene in content["scenes"]:
        scene["targetDurationMs"] = SCENE_MS
        scene["narration"] = " ".join(scene["narration"].split()[:18])
    return Storyboard.model_validate(content)


def request_for(
    storyboard: Storyboard, *, fixture: str = "default", target: str | None = None, **options: Any
) -> CustomRenderRequest:
    return CustomRenderRequest(
        storyboard=storyboard,
        scenes=[
            load_scene_fixture(fixture if target in (None, scene.id) else "default", scene.id)
            for scene in storyboard.scenes
        ],
        options=CustomRenderOptions(voice_id=None, **options),
    )


async def submit(env: PipelineEnv, request: CustomRenderRequest, *, max_credits: int = 500) -> UUID:
    view = await env.generation.service.create_custom_job(
        env.generation.database.transaction,
        env.generation.primary_id,
        request,
        idempotency_key=f"custom-{new_id()}",
        max_credits=max_credits,
    )
    return view.id


async def stages_of(env: PipelineEnv, job_id: UUID) -> list[str]:
    async with env.generation.database.transaction() as session:
        rows = await session.execute(
            text("SELECT payload->>'stage' FROM job_events WHERE job_id = :job AND type = 'stage.started' ORDER BY id"),
            {"job": job_id},
        )
        return [row[0] for row in rows]


async def test_a_valid_custom_render_completes_and_charges_within_the_reservation(pipeline_env: PipelineEnv) -> None:
    env = pipeline_env
    await env.fund(FUNDS)

    job_id = await submit(env, request_for(short_storyboard()))
    await env.runner().run(job_id)

    job = await env.job(job_id)
    assert job["status"] == "completed", (job["errorCode"], job["errorMessage"])
    assert job["source"] == "mcp"
    assert job["options"]["customRender"] == {"autoRepair": False}
    assert 0 < job["creditsCharged"] <= job["creditsReserved"]
    assert await env.generation.wallet(env.generation.primary_id) == (FUNDS - job["creditsCharged"], 0)
    stages = await stages_of(env, job_id)
    assert stages[:5] == ["intake", "voice", "scenes", "compose", "validate"]
    assert "plan" not in stages
    assert {task.value for task in env.llm_calls} <= {"guard"}


async def test_an_invalid_custom_render_is_rejected_without_a_job_or_a_charge(pipeline_env: PipelineEnv) -> None:
    env = pipeline_env
    await env.fund(FUNDS)
    storyboard = short_storyboard()

    with pytest.raises(SubmissionInvalidError):
        await submit(env, request_for(storyboard, fixture="broken-syntax", target=storyboard.scenes[1].id))

    assert await env.generation.scalar("SELECT count(*) FROM jobs") == 0
    assert await env.generation.wallet(env.generation.primary_id) == (FUNDS, 0)


async def test_a_sandbox_failure_without_auto_repair_ends_failed_with_its_report_and_no_charge(
    pipeline_env: PipelineEnv,
) -> None:
    env = pipeline_env
    await env.fund(FUNDS)
    storyboard = short_storyboard()

    job_id = await submit(env, request_for(storyboard, fixture="broken-contrast", target=storyboard.scenes[0].id))
    await env.runner().run(job_id)

    job = await env.job(job_id)
    assert job["status"] == "failed"
    assert job["errorCode"] == "validation_failed"
    assert job["creditsCharged"] is None
    assert job["validationReport"]["valid"] is False
    assert job["validationReport"]["errors"] >= 1
    assert await env.generation.wallet(env.generation.primary_id) == (FUNDS, 0)
    assert job["renderId"] is None


async def test_auto_repair_completes_the_same_submission_and_charges_at_most_the_estimate(
    pipeline_env: PipelineEnv,
) -> None:
    env = pipeline_env
    await env.fund(FUNDS)
    storyboard = short_storyboard()
    request = request_for(storyboard, fixture="broken-contrast", target=storyboard.scenes[0].id, auto_repair=True)

    job_id = await submit(env, request)
    await env.runner().run(job_id)

    job = await env.job(job_id)
    assert job["status"] == "completed", (job["errorCode"], job["errorMessage"])
    assert job["creditsCharged"] <= job["creditsEstimated"]
    assert "repair" in await stages_of(env, job_id)


async def test_the_submitted_modules_are_stored_on_the_approved_storyboard(pipeline_env: PipelineEnv) -> None:
    env = pipeline_env
    await env.fund(FUNDS)
    storyboard = short_storyboard()

    job_id = await submit(env, request_for(storyboard))

    async with env.generation.database.transaction() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT s.scene_key, s.status, s.module->>'sceneId', b.origin, b.approved_at IS NOT NULL "
                    "FROM scenes s JOIN storyboards b ON b.id = s.storyboard_id WHERE b.job_id = :job "
                    "ORDER BY s.position"
                ),
                {"job": job_id},
            )
        ).all()
    assert [row[0] for row in rows] == [scene.id for scene in storyboard.scenes]
    assert all(row[1] == "generated" and row[2] == row[0] and row[3] == "user" and row[4] for row in rows)
