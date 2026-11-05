from collections.abc import Mapping, Sequence
from uuid import uuid4

from pydantic import BaseModel
from tests.fakes.pipeline import IssueRule, always_broken, broken_on_checks, broken_until_fallback, make_job
from tests.scene_support import load_scene_fixture
from tests.unit.engine.ai.graphs.support import Harness, build_harness
from tests.unit.engine.ai.support import clean_storyboard

from motionile.engine.ai.graphs.deps import PipelineConfig
from motionile.engine.ai.graphs.run import RunOutcome
from motionile.engine.ai.guardrails.decision import GuardDecision
from motionile.engine.ai.guardrails.policy import PolicyCode
from motionile.engine.ai.job_options import JobOptions
from motionile.engine.ai.llm.models import LlmTask
from motionile.engine.ai.ports import SceneAttemptKind, SceneRecord, StoredStoryboard
from motionile.engine.ai.scenes.models import SceneModule
from motionile.engine.ai.storyboard import Storyboard

SCENE_IDS = ("hook", "recap")
TARGET = "recap"


def custom_options(storyboard: Storyboard, *, auto_repair: bool) -> JobOptions:
    return JobOptions.model_validate(
        {
            "durationSeconds": storyboard.target_duration_ms // 1000,
            "aspects": list(storyboard.aspects),
            "style": storyboard.style_skill,
            "voiceId": str(uuid4()),
            "language": storyboard.language,
            "webSearch": "off",
            "customRender": {"autoRepair": auto_repair},
        }
    )


def submitted(storyboard: Storyboard, broken: str | None = None) -> dict[str, SceneModule]:
    return {
        scene.id: load_scene_fixture("broken-syntax" if scene.id == broken else "default", scene.id)
        for scene in storyboard.scenes
    }


def custom_harness(
    *,
    auto_repair: bool = False,
    broken: str | None = None,
    rules: Sequence[IssueRule] = (),
    config: PipelineConfig | None = None,
    overrides: Mapping[LlmTask, Sequence[BaseModel | Exception]] | None = None,
) -> Harness:
    storyboard = clean_storyboard()
    job = make_job(options=custom_options(storyboard, auto_repair=auto_repair))
    harness = build_harness(job=job, rules=rules, config=config, overrides=overrides)
    stored = StoredStoryboard(id=uuid4(), version=1, content=storyboard, approved=True)
    harness.store.storyboards.append(stored)
    harness.store.approved_ids.add(stored.id)
    modules = submitted(storyboard, broken)
    for scene in storyboard.scenes:
        harness.store.records[scene.id] = SceneRecord(
            scene_id=scene.id, position=scene.position, module=modules[scene.id], attempts=0, is_fallback=False
        )
    return harness


async def test_a_valid_submission_runs_from_voice_to_render_without_planning_or_scene_writing() -> None:
    harness = custom_harness()

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.store.stage_names == ["intake", "voice", "scenes", "compose", "validate", "render", "finalize"]
    assert harness.tasks[LlmTask.PLAN] == 0
    assert harness.tasks[LlmTask.SCENE] == 0
    assert harness.tasks[LlmTask.REPAIR] == 0
    assert harness.tasks[LlmTask.VISION_REVIEW] == 0
    assert harness.tasks[LlmTask.GUARD] == 1
    assert harness.store.completed_duration_ms is not None
    assert len(harness.renders.started) == 1
    assert harness.router.calls == []


async def test_the_render_uses_the_submitted_modules_unchanged() -> None:
    harness = custom_harness()

    await harness.run()

    (_, html) = harness.renders.started[0]
    assert all(f'data-scene="{scene_id}"' in html for scene_id in SCENE_IDS)
    assert harness.store.saved_modules == []
    assert all(not record.is_fallback for record in harness.store.records.values())


async def test_a_sandbox_failure_without_auto_repair_fails_the_job_with_validation_failed() -> None:
    harness = custom_harness(rules=(always_broken(TARGET),))

    outcome = await harness.run()

    assert outcome is RunOutcome.FAILED
    assert harness.store.failure is not None
    assert harness.store.failure[0] == "validation_failed"
    assert harness.renders.started == []
    assert harness.tasks[LlmTask.REPAIR] == 0
    report = harness.store.validation_report
    assert report["valid"] is False
    assert report["errors"] == 1
    assert "reject" not in harness.store.stage_names


async def test_static_findings_without_auto_repair_fail_before_composition_with_a_stored_report() -> None:
    harness = custom_harness(broken=TARGET)

    outcome = await harness.run()

    assert outcome is RunOutcome.FAILED
    assert harness.store.failure is not None
    assert harness.store.failure[0] == "validation_failed"
    assert harness.checker.checked_html == []
    issues = harness.store.validation_report["issues"]
    assert isinstance(issues, list)
    assert {str(issue["sceneId"]) for issue in issues if isinstance(issue, dict)} == {TARGET}


async def test_auto_repair_fixes_a_failing_scene_through_the_repair_loop_and_then_renders() -> None:
    harness = custom_harness(auto_repair=True, rules=(broken_on_checks(TARGET, {0}),))

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.tasks[LlmTask.REPAIR] == 1
    assert [saved.kind for saved in harness.store.saved_modules] == [SceneAttemptKind.REPAIR]
    assert harness.tasks[LlmTask.VISION_REVIEW] >= 1
    assert harness.tasks[LlmTask.PLAN] == 0
    assert harness.tasks[LlmTask.SCENE] == 0


async def test_auto_repair_repairs_static_findings_before_the_first_composition() -> None:
    harness = custom_harness(auto_repair=True, broken=TARGET)

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.tasks[LlmTask.REPAIR] == 1
    assert harness.store.stage_names[:4] == ["intake", "voice", "scenes", "repair"]


async def test_auto_repair_falls_back_when_repairs_are_exhausted() -> None:
    harness = custom_harness(
        auto_repair=True, rules=(broken_until_fallback(TARGET),), config=PipelineConfig(render_poll_seconds=0.001)
    )

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.store.records[TARGET].is_fallback
    assert harness.tasks[LlmTask.REPAIR] == PipelineConfig().max_repairs


async def test_an_output_guard_refusal_fails_the_job_before_any_narration() -> None:
    refusal = GuardDecision(verdict="refuse", code=PolicyCode.HARASSMENT)
    harness = custom_harness(overrides={LlmTask.GUARD: [refusal]})

    outcome = await harness.run()

    assert outcome is RunOutcome.FAILED
    assert harness.store.failure is not None
    assert harness.store.failure[0] == PolicyCode.OUTPUT_BLOCKED.value
    assert harness.narrator.calls == []


async def test_a_submitted_module_that_carries_a_prompt_canary_is_blocked() -> None:
    harness = custom_harness()
    canary = next(iter(harness.prompts.prompts.values())).canary
    record = harness.store.records[TARGET]
    assert record.module is not None
    leaking = record.module.model_copy(update={"builder": f"const note = {canary!r};\n{record.module.builder}"})
    harness.store.records[TARGET] = SceneRecord(TARGET, record.position, leaking, 0, is_fallback=False)

    outcome = await harness.run()

    assert outcome is RunOutcome.FAILED
    assert harness.store.failure is not None
    assert harness.store.failure[0] == "output_blocked"
    assert harness.narrator.calls == []


async def test_a_job_without_its_modules_fails_as_an_invalid_composition() -> None:
    harness = custom_harness()
    del harness.store.records[TARGET]

    outcome = await harness.run()

    assert outcome is RunOutcome.FAILED
    assert harness.store.failure is not None
    assert harness.store.failure[0] == "composition_invalid"


async def test_a_retry_after_the_render_resumes_without_a_second_narration() -> None:
    harness = custom_harness()
    await harness.run()
    narrations = len(harness.narrator.calls)

    again = harness.restarted()
    await again.run()

    assert len(again.narrator.calls) == narrations
    assert len(again.renders.started) == 1
