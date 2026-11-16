from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel
from tests.fakes.pipeline import IssueRule, always_broken, broken_on_checks, broken_until_fallback, make_job
from tests.fakes.references import (
    FakeKnowledgeRetriever,
    FakeRecorder,
    FakeWebSearchGateway,
    StaticPins,
    StaticUserSkills,
    passage,
    user_loaded,
    user_summary,
)
from tests.scene_support import load_scene_fixture
from tests.unit.engine.ai.graphs.support import Harness, build_harness
from tests.unit.engine.ai.support import clean_storyboard

from motionile.engine.ai.citations import append_sources_card
from motionile.engine.ai.graphs.deps import PipelineConfig
from motionile.engine.ai.graphs.run import RunOutcome
from motionile.engine.ai.guardrails.decision import GuardDecision
from motionile.engine.ai.guardrails.policy import PolicyCode
from motionile.engine.ai.job_options import JobOptions
from motionile.engine.ai.llm.models import LlmTask
from motionile.engine.ai.ports import (
    ContextProvider,
    JobSnapshot,
    SceneAttemptKind,
    SceneRecord,
    SkillLayer,
    StoredStoryboard,
)
from motionile.engine.ai.references.ports import (
    JobContextRecorder,
    KnowledgeRetriever,
    RetrievedPassage,
    RetrievedPassages,
    WebPageSource,
)
from motionile.engine.ai.references.web import WebSearchContextProvider
from motionile.engine.ai.scenes.models import SceneModule
from motionile.engine.ai.skills.ports import PinnedSkill, PinnedSkills, UserSkillCatalog
from motionile.engine.ai.storyboard import Storyboard

SCENE_IDS = ("hook", "recap")
TARGET = "recap"


def custom_options(storyboard: Storyboard, *, auto_repair: bool, **extra: object) -> JobOptions:
    return JobOptions.model_validate(
        {
            "durationSeconds": storyboard.target_duration_ms // 1000,
            "aspects": list(storyboard.aspects),
            "style": storyboard.style_skill,
            "voiceId": str(uuid4()),
            "language": storyboard.language,
            "webSearch": "off",
            "customRender": {"autoRepair": auto_repair},
            **extra,
        }
    )


def submitted(storyboard: Storyboard, broken: str | None = None) -> dict[str, SceneModule]:
    return {
        scene.id: load_scene_fixture("broken-syntax" if scene.id == broken else "default", scene.id)
        for scene in storyboard.scenes
    }


@dataclass(frozen=True)
class Context:
    providers: Sequence[ContextProvider] = ()
    retriever: KnowledgeRetriever | None = None
    recorder: JobContextRecorder | None = None
    pins: PinnedSkills | None = None
    user_skills: UserSkillCatalog | None = None


def custom_harness(  # noqa: PLR0913
    *,
    auto_repair: bool = False,
    broken: str | None = None,
    rules: Sequence[IssueRule] = (),
    config: PipelineConfig | None = None,
    overrides: Mapping[LlmTask, Sequence[BaseModel | Exception]] | None = None,
    storyboard: Storyboard | None = None,
    options: Mapping[str, object] | None = None,
    context: Context | None = None,
) -> Harness:
    board = storyboard or clean_storyboard()
    used = context or Context()
    job = make_job(options=custom_options(board, auto_repair=auto_repair, **(options or {})))
    harness = build_harness(
        job=job,
        rules=rules,
        config=config,
        overrides=overrides,
        providers=used.providers,
        retriever=used.retriever,
        recorder=used.recorder,
        pinned_skills=used.pins,
        user_skills=used.user_skills,
    )
    stored = StoredStoryboard(id=uuid4(), version=1, content=board, approved=True)
    harness.store.storyboards.append(stored)
    harness.store.approved_ids.add(stored.id)
    modules = submitted(board, broken)
    for scene in board.scenes:
        if scene.is_sources_card:
            continue
        harness.store.records[scene.id] = SceneRecord(
            scene_id=scene.id, position=scene.position, module=modules[scene.id], attempts=0, is_fallback=False
        )
    return harness


async def test_a_valid_submission_runs_from_voice_to_render_without_planning_or_scene_writing() -> None:
    harness = custom_harness()

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.store.stage_names == [
        "intake",
        "context",
        "voice",
        "scenes",
        "compose",
        "validate",
        "render",
        "finalize",
    ]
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
    assert harness.store.stage_names[:5] == ["intake", "context", "voice", "scenes", "repair"]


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


def cited_storyboard(cited: RetrievedPassage) -> Storyboard:
    board = clean_storyboard()
    scenes = [
        scene.model_copy(update={"citations": [cited.chunk_id]}) if scene.id == "hook" else scene
        for scene in board.scenes
    ]
    return append_sources_card(board.model_copy(update={"scenes": scenes}))


async def test_a_custom_render_with_web_search_records_the_pages_and_reports_the_search() -> None:
    page = WebPageSource(source_id=uuid4(), title="TCP handshake explained", uri="https://example.org/tcp")
    gateway = FakeWebSearchGateway(page)
    recorder = FakeRecorder()
    harness = custom_harness(
        options={"webSearch": "on"},
        context=Context(providers=[WebSearchContextProvider(gateway)], recorder=recorder),
    )

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert len(gateway.calls) == 1
    (record,) = recorder.records
    assert [(source.kind, source.uri) for source in record.sources] == [("web", "https://example.org/tcp")]
    (ready,) = [event for event in harness.store.events if event.type == "context.ready"]
    assert ready.payload["webSearched"] is True
    assert ready.payload["webSourceIds"] == [str(page.source_id)]


async def test_a_custom_render_without_web_search_never_searches() -> None:
    gateway = FakeWebSearchGateway()
    harness = custom_harness(context=Context(providers=[WebSearchContextProvider(gateway)], recorder=FakeRecorder()))

    await harness.run()

    assert gateway.calls == []


async def test_the_sources_card_is_built_by_code_from_the_cited_passages_and_the_web_pages() -> None:
    cited = passage("Sequence numbers count bytes.", title="RFC 9293", uri="https://www.rfc-editor.org/rfc/rfc9293")
    page = WebPageSource(source_id=uuid4(), title="TCP handshake explained", uri="https://example.org/tcp")
    recorder = FakeRecorder()
    harness = custom_harness(
        storyboard=cited_storyboard(cited),
        options={"webSearch": "on", "showSourcesCard": True, "sourceIds": [str(cited.source_id)]},
        context=Context(
            providers=[WebSearchContextProvider(FakeWebSearchGateway(page))],
            retriever=FakeKnowledgeRetriever(cited),
            recorder=recorder,
        ),
    )

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    card = harness.store.records["sources"]
    assert card.module is not None
    assert not card.is_fallback
    text = card.module.model_dump_json()
    assert "RFC 9293" in text
    assert "TCP handshake explained" in text
    (record,) = recorder.records
    assert [source.title for source in record.sources] == ["RFC 9293", "TCP handshake explained"]
    (_, html) = harness.renders.started[0]
    assert 'data-scene="sources"' in html


class OnceFailingCardLookup(FakeKnowledgeRetriever):
    def __init__(self, *passages: RetrievedPassage) -> None:
        super().__init__(*passages)
        self.failed = False

    async def passages_by_ids(self, job: JobSnapshot, chunk_ids: Sequence[UUID]) -> RetrievedPassages:
        if len(self.lookups) == 1 and not self.failed:
            self.failed = True
            raise RuntimeError("worker lost")
        return await super().passages_by_ids(job, chunk_ids)


async def test_a_scenes_stage_resumed_after_a_crash_keeps_the_web_pages_for_the_sources_card() -> None:
    cited = passage("Sequence numbers count bytes.", title="RFC 9293", uri="https://www.rfc-editor.org/rfc/rfc9293")
    page = WebPageSource(source_id=uuid4(), title="TCP handshake explained", uri="https://example.org/tcp")
    gateway = FakeWebSearchGateway(page)
    retriever = OnceFailingCardLookup(cited)
    harness = custom_harness(
        storyboard=cited_storyboard(cited),
        options={"webSearch": "on", "showSourcesCard": True, "sourceIds": [str(cited.source_id)]},
        context=Context(providers=[WebSearchContextProvider(gateway)], retriever=retriever, recorder=FakeRecorder()),
    )
    with pytest.raises(RuntimeError):
        await harness.run()

    outcome = await harness.restarted().run()

    assert outcome is RunOutcome.FINISHED
    assert len(gateway.calls) == 1
    card = harness.store.records["sources"]
    assert card.module is not None
    assert "TCP handshake explained" in card.module.model_dump_json()


async def test_a_users_own_style_skill_drives_the_composition_and_is_recorded() -> None:
    board = clean_storyboard().model_copy(update={"style_skill": "my-ink"})
    summary = replace(user_summary("my-ink", SkillLayer.STYLE), is_user=True)
    loaded = user_loaded(summary, tokens={"--mo-accent": "#ff5a1f"})
    skill_id = uuid4()
    recorder = FakeRecorder()
    harness = custom_harness(
        storyboard=board,
        options={"style": "my-ink", "pinnedSkillIds": [str(skill_id)]},
        context=Context(
            pins=StaticPins(PinnedSkill(skill_id=skill_id, is_user=True, summary=summary)),
            user_skills=StaticUserSkills((skill_id, summary, loaded)),
            recorder=recorder,
        ),
    )

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    (_, html) = harness.renders.started[0]
    assert "#ff5a1f" in html
    (record,) = recorder.records
    assert [(use.slug, use.user, use.pinned) for use in record.skills] == [("my-ink", True, True)]


async def test_a_style_pin_that_is_not_the_storyboard_style_fails_the_job() -> None:
    summary = replace(user_summary("other-style", SkillLayer.STYLE), is_user=True)
    skill_id = uuid4()
    harness = custom_harness(
        options={"pinnedSkillIds": [str(skill_id)]},
        context=Context(
            pins=StaticPins(PinnedSkill(skill_id=skill_id, is_user=True, summary=summary)),
            user_skills=StaticUserSkills((skill_id, summary, user_loaded(summary))),
        ),
    )

    outcome = await harness.run()

    assert outcome is RunOutcome.FAILED
    assert harness.store.failure is not None
    assert harness.store.failure[0] == "pinned_skill_unavailable"
