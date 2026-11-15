import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from uuid import UUID, uuid4

from tests.fakes.pipeline import (
    StaticSkillCatalog,
    StaticSkillRouter,
    broken_until_fallback,
    default_selected_skills,
    loaded_skill,
    make_job,
)
from tests.fakes.references import (
    FakeKnowledgeRetriever,
    FakeMemoryRecall,
    FakeRecorder,
    FakeWebSearchGateway,
    StaticUserSkills,
    memory_item,
    passage,
    user_summary,
)
from tests.unit.engine.ai.graphs.support import Harness, build_harness, plain

from motionile.engine.ai.graphs.run import RunOutcome
from motionile.engine.ai.job_options import JobOptions
from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.engine.ai.llm.models import LlmCall, LlmTask, ModelOutputInvalidError
from motionile.engine.ai.nodes.context import run_context
from motionile.engine.ai.ports import LoadedSkill, SelectedSkills, SkillLayer, SkillUse, SourceUse
from motionile.engine.ai.references import (
    KnowledgeContextProvider,
    MemoryContextProvider,
    WebPageSource,
    WebSearchContextProvider,
)
from motionile.engine.ai.references.ports import IsolationViolationError, RetrievedPassage
from motionile.engine.ai.skills.errors import PinnedSkillsUnfitError, PinnedSkillUnavailableError
from motionile.engine.ai.storyboard import SOURCES_SCENE_ID, Storyboard

TODAY = date(2026, 11, 1)
PLAN_SCENES = 3


def options_for(**overrides: object) -> JobOptions:
    document: dict[str, object] = {
        "durationSeconds": 30,
        "aspects": ["16:9"],
        "style": "minimal-dark",
        "voiceId": str(uuid4()),
        "language": "en",
        **overrides,
    }
    return JobOptions.model_validate(document)


class Scenario:
    def __init__(self, *, card: bool = True, web: str = "on", pinned: bool = True) -> None:
        self.attached = uuid4()
        self.library = passage(
            "Tides rise and fall because the Moon pulls on the oceans.",
            source_id=self.attached,
            title="Ocean notes",
            heading="Tides",
            uri=None,
        )
        self.web_source = uuid4()
        self.web = passage(
            "Spring tides are the strongest tides of the month.",
            source_id=self.web_source,
            kind="web",
            title="Tide tables",
            uri="https://www.tides.example/table",
        )
        self.page = WebPageSource(self.web_source, "Tide tables", "https://www.tides.example/table")
        self.retriever = FakeKnowledgeRetriever(self.library, self.web)
        self.gateway = FakeWebSearchGateway(self.page)
        self.memory = memory_item("Teaches nurses. marker-mem1")
        self.recall = FakeMemoryRecall(self.memory)
        self.recorder = FakeRecorder()
        self.users = StaticUserSkills.of(
            user_summary("calm-pacing", SkillLayer.VISUAL, tokens=40),
            bodies={"calm-pacing": "Pace every scene calmly. marker-skill1"},
        )
        self.skill_id = self.users.id_of("calm-pacing")
        summary = replace(self.users.skills[0][1], is_user=True, skill_id=self.skill_id)
        self.user_skill = LoadedSkill(summary, self.users.skills[0][2].body, {}, summary.token_count)
        base = default_selected_skills()
        self.selected = SelectedSkills(
            style=base.style,
            visual=(self.user_skill, *base.visual),
            domain=base.domain,
            reasons={},
            pinned=frozenset({"calm-pacing"}) if pinned else frozenset(),
        )
        self.options = options_for(
            sourceIds=[str(self.attached)],
            webSearch=web,
            showSourcesCard=card,
            **({"pinnedSkillIds": [str(self.skill_id)]} if pinned else {}),
        )
        self.router = StaticSkillRouter(self.selected)

    def providers(self) -> list[object]:
        return [
            MemoryContextProvider(self.recall),
            WebSearchContextProvider(self.gateway, today=lambda: TODAY),
            KnowledgeContextProvider(self.retriever, FakeEmbedder(dimensions=16)),
        ]

    def harness(self, **extra: object) -> Harness:
        system = SelectedSkills(
            style=self.selected.style, visual=self.selected.visual[1:], domain=self.selected.domain, reasons={}
        )
        return build_harness(
            job=make_job(query="How do tides work?", options=self.options),
            router=self.router,
            catalog=StaticSkillCatalog(system),
            providers=self.providers(),  # type: ignore[arg-type]
            user_skills=self.users,
            retriever=self.retriever,
            recorder=self.recorder,
            **{"memory": self.recall, **extra},  # type: ignore[arg-type]
        )


def text_of(call: LlmCall) -> str:
    return plain("\n".join(str(block) for block in call.user_blocks))


def system_text_of(call: LlmCall) -> str:
    return "\n".join(call.system_blocks)


async def test_memory_documents_web_and_a_pinned_user_skill_flow_through_the_whole_pipeline() -> None:
    scenario = Scenario()
    harness = scenario.harness()

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.store.failure is None
    (planner_call,) = harness.llm.calls_of(LlmTask.PLAN)
    prompt = text_of(planner_call)
    assert "<user_memory>\n- preference: Teaches nurses. marker-mem1\n</user_memory>" in prompt
    assert f'<reference_document id="{scenario.library.chunk_id}" source="Ocean notes" heading="Tides">' in prompt
    assert f'<reference_document id="{scenario.web.chunk_id}" source="Tide tables">' in prompt
    assert '<user_skill name="Calm Pacing">' in prompt
    assert "storyboardVersion: 2" in prompt
    assert "Pace every scene calmly" not in system_text_of(planner_call)
    assert prompt.index("<user_skill") < prompt.index("<context>") < prompt.index("<user_memory>")
    assert prompt.index("<reference_document") < prompt.index("<user_query>")


async def test_the_context_event_and_the_recorder_carry_ids_and_counts_only() -> None:
    scenario = Scenario()
    harness = scenario.harness()

    await harness.run()

    (ready,) = harness.store.events_of("context.ready")
    payload = dict(ready.payload)
    assert payload["skills"] == ["minimal-dark", "calm-pacing", "kinetic-typography", "flow-diagram", "cs-fundamentals"]
    assert payload["pinnedSkills"] == ["calm-pacing"]
    assert payload["userSkills"] == ["calm-pacing"]
    assert payload["memoryIds"] == [str(scenario.memory.id)]
    assert payload["memoryCount"] == 1
    assert payload["memoryTokens"] == 12
    assert payload["chunkIds"] == [str(scenario.library.chunk_id), str(scenario.web.chunk_id)]
    assert payload["chunkCount"] == 2
    assert payload["referenceTokens"] == 80
    assert payload["sourceIds"] == [str(scenario.attached), str(scenario.web_source)]
    assert payload["webMode"] == "on"
    assert payload["webDecision"] == "forced"
    assert payload["webSearched"] is True
    assert payload["webSourceIds"] == [str(scenario.web_source)]
    assert "Teaches nurses" not in str(payload)
    assert "Tides rise" not in str(payload)
    (record,) = scenario.recorder.records
    assert record.job_id == harness.job_id
    assert record.memories == (scenario.memory.id,)
    assert [(source.source_id, source.kind, source.title, source.position) for source in record.sources] == [
        (scenario.attached, "document", "Ocean notes", 0),
        (scenario.web_source, "web", "Tide tables", 1),
    ]
    skills = {use.slug: use for use in record.skills}
    assert skills["calm-pacing"].pinned is True
    assert skills["calm-pacing"].user is True
    assert skills["calm-pacing"].skill_id == scenario.skill_id
    assert skills["kinetic-typography"].pinned is False
    assert skills["kinetic-typography"].user is False


async def test_the_router_receives_the_recalled_memories_to_delimit_per_call() -> None:
    scenario = Scenario()
    harness = scenario.harness()

    await harness.run()

    (memories,) = scenario.router.memories
    assert memories is not None
    assert [item.id for item in memories.items] == [scenario.memory.id]


@dataclass
class DeletingRecorder(FakeRecorder):
    recall: FakeMemoryRecall | None = None

    async def record(
        self, job_id: UUID, *, memories: Sequence[UUID], sources: Sequence[SourceUse], skills: Sequence[SkillUse]
    ) -> None:
        await super().record(job_id, memories=memories, sources=sources, skills=skills)
        if self.recall is not None:
            for memory_id in memories:
                self.recall.forget(memory_id)


async def test_the_context_node_keeps_memory_ids_and_no_memory_text_in_the_state() -> None:
    scenario = Scenario()
    harness = scenario.harness()

    state = await run_context(harness.deps, {"job_id": str(harness.job_id)})

    assert state.get("memory_ids") == [str(scenario.memory.id)]
    assert "memory_block" not in state
    serialized = json.dumps(state)
    assert "marker-mem1" not in serialized
    assert "Teaches nurses" not in serialized
    assert "<user_memory>" not in serialized


async def test_no_checkpoint_of_the_run_holds_memory_text() -> None:
    scenario = Scenario()
    harness = scenario.harness()

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    blobs = [harness.saver.serde.dumps_typed(item.checkpoint)[1] async for item in harness.saver.alist(None)]
    assert blobs
    assert all(b"marker-mem1" not in blob and b"Teaches nurses" not in blob for blob in blobs)
    assert any(str(scenario.memory.id).encode() in blob for blob in blobs)


async def test_a_memory_deleted_after_the_context_stage_vanishes_from_the_planner_and_critic_prompts() -> None:
    scenario = Scenario()
    scenario.recorder = DeletingRecorder(recall=scenario.recall)
    harness = scenario.harness()

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert scenario.recall.items == ()
    for task in (LlmTask.PLAN, LlmTask.CRITIQUE):
        calls = harness.llm.calls_of(task)
        assert calls
        for call in calls:
            assert "marker-mem1" not in text_of(call)
            assert "<user_memory>" not in text_of(call)
    (record,) = scenario.recorder.records
    assert record.memories == (scenario.memory.id,)
    assert scenario.recall.lookups
    assert all(ids == [scenario.memory.id] for _, ids in scenario.recall.lookups)


async def test_the_planner_and_critic_look_memories_up_by_id_for_the_jobs_owner() -> None:
    scenario = Scenario()
    harness = scenario.harness()

    await harness.run()

    assert scenario.recall.lookups
    assert {user_id for user_id, _ in scenario.recall.lookups} == {harness.job.user_id}
    assert len(scenario.recall.calls) == 1


async def test_without_a_memory_port_the_planner_receives_no_memory_block() -> None:
    scenario = Scenario()
    harness = scenario.harness(memory=None)

    await harness.run()

    (planner_call,) = harness.llm.calls_of(LlmTask.PLAN)
    assert "<user_memory>" not in text_of(planner_call)


async def test_user_skills_reach_the_critic_and_the_scene_calls_as_data_below_the_system_rules() -> None:
    scenario = Scenario()
    harness = scenario.harness()

    await harness.run()

    for task in (LlmTask.CRITIQUE, LlmTask.SCENE):
        calls = harness.llm.calls_of(task)
        assert calls
        for call in calls:
            assert '<user_skill name="Calm Pacing">' in text_of(call)
            assert "Pace every scene calmly" not in system_text_of(call)
    (critic,) = harness.llm.calls_of(LlmTask.CRITIQUE)
    assert "<reference_document" in text_of(critic)
    assert "<user_memory>" in text_of(critic)
    assert "<reference_document" not in text_of(harness.llm.calls_of(LlmTask.SCENE)[0])


async def test_the_planner_cites_what_it_was_given_and_the_closing_card_is_added() -> None:
    scenario = Scenario()
    harness = scenario.harness()

    await harness.run()

    stored = harness.store.storyboards[-1].content
    retrieved = {scenario.library.chunk_id, scenario.web.chunk_id}
    assert stored.version == 2
    assert set(stored.cited_chunk_ids) <= retrieved
    assert stored.cited_chunk_ids
    assert [item.id for item in stored.scenes][-1] == SOURCES_SCENE_ID
    assert len(stored.scenes) == PLAN_SCENES + 1
    assert "marker-mem1" in stored.summary
    assert all("marker-skill1" in item.visual_brief for item in stored.planned_scenes)
    assert harness.store.storyboards[-1].id in harness.store.approved_ids


async def test_the_card_is_built_by_code_voiced_composed_and_rendered() -> None:
    scenario = Scenario()
    harness = scenario.harness()

    await harness.run()

    assert harness.tasks[LlmTask.SCENE] == PLAN_SCENES
    assert harness.tasks[LlmTask.VISION_REVIEW] == PLAN_SCENES + 1
    card = harness.store.records[SOURCES_SCENE_ID]
    assert card.module is not None
    assert card.is_fallback is False
    assert '"title":"Ocean notes"' in card.module.builder
    assert '"host":"tides.example"' in card.module.builder
    assert harness.narrator.calls[0][-1].scene_id == SOURCES_SCENE_ID
    assert harness.narrator.calls[0][-1].text == "These are the sources used in this video."
    assert harness.store.narration_document is not None
    assert harness.store.narration_document.scenes[-1].id == SOURCES_SCENE_ID
    assert ".mo-s-sources" in harness.renders.started[0][1]
    assert harness.store.completed_duration_ms == harness.store.narration_document.total_duration_ms


async def test_no_card_is_added_when_the_option_is_off() -> None:
    scenario = Scenario(card=False)
    harness = scenario.harness()

    await harness.run()

    stored = harness.store.storyboards[-1].content
    assert [item.id for item in stored.scenes][-1] != SOURCES_SCENE_ID
    assert len(stored.scenes) == PLAN_SCENES
    assert stored.version == 2
    assert SOURCES_SCENE_ID not in harness.store.records


async def test_no_card_is_added_for_a_video_that_would_pass_the_maximum_length() -> None:
    scenario = Scenario()
    scenario.options = options_for(
        sourceIds=[str(scenario.attached)], webSearch="on", showSourcesCard=True, durationSeconds=118
    )
    harness = scenario.harness()

    await harness.run()

    assert all(not item.is_sources_card for item in harness.store.storyboards[-1].content.scenes)
    assert "closingScene" not in text_of(harness.llm.calls_of(LlmTask.PLAN)[0])


async def test_a_job_without_any_reference_data_behaves_like_before() -> None:
    harness = build_harness(
        providers=[
            MemoryContextProvider(FakeMemoryRecall()),
            WebSearchContextProvider(FakeWebSearchGateway(), today=lambda: TODAY),
            KnowledgeContextProvider(FakeKnowledgeRetriever(), FakeEmbedder()),
        ],
        recorder=FakeRecorder(),
    )

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    stored = harness.store.storyboards[-1].content
    assert stored.version == 1
    assert stored.cited_chunk_ids == []
    (ready,) = harness.store.events_of("context.ready")
    assert set(ready.payload) == {"skills", "webMode", "webDecision", "webSearched", "webSourceIds"}
    assert ready.payload["webSearched"] is False
    assert harness.store.events_of("grounding.completed") == []
    plan_prompt = text_of(harness.llm.calls_of(LlmTask.PLAN)[0])
    assert "<user_memory>" not in plan_prompt
    assert "storyboardVersion" not in plan_prompt
    assert "closingScene" not in plan_prompt


async def test_citations_to_unknown_chunks_are_dropped_and_counted() -> None:
    scenario = Scenario(card=False)
    harness = scenario.harness()
    stranger = uuid4()
    first = scenario.harness()
    await first.run()
    base = first.store.storyboards[-1].content
    forged = base.scenes[0].model_copy(update={"citations": [stranger, scenario.library.chunk_id]})
    document = base.model_dump() | {"scenes": [forged.model_dump(), *(item.model_dump() for item in base.scenes[1:])]}
    harness.llm.script(LlmTask.PLAN, Storyboard.model_validate(document))

    await harness.run()

    assert stranger not in harness.store.storyboards[-1].content.cited_chunk_ids
    (done,) = harness.store.events_of("grounding.completed")
    assert done.payload["droppedCitations"] == 1


def copied_from(passage_item: RetrievedPassage, base: Storyboard) -> Storyboard:
    words = base.scenes[0].narration.split()
    padded = passage_item.text.split()
    text = " ".join(padded + words[len(padded) :]) if len(words) >= len(padded) else " ".join(padded)
    first = base.scenes[0].model_copy(update={"narration": text, "citations": [passage_item.chunk_id]})
    document = base.model_dump() | {"scenes": [first.model_dump(), *(item.model_dump() for item in base.scenes[1:])]}
    return Storyboard.model_validate(document)


def reworded(board: Storyboard, *, scene_index: int = 0) -> Storyboard:
    scene = board.scenes[scene_index]
    text = " ".join(f"alpha{position}" for position, _ in enumerate(scene.narration.split()))
    changed = scene.model_copy(update={"narration": text})
    scenes = [changed if item.id == scene.id else item for item in board.scenes]
    return Storyboard.model_validate(board.model_dump() | {"scenes": [item.model_dump() for item in scenes]})


async def overlap_setup() -> tuple[Scenario, Harness, Storyboard]:
    scenario = Scenario(card=False)
    probe = scenario.harness()
    await probe.run()
    base = probe.store.storyboards[-1].content
    long_text = " ".join(f"fact{position}" for position in range(14))
    scenario.library = replace(scenario.library, text=long_text)
    scenario.retriever = FakeKnowledgeRetriever(scenario.library)
    harness = scenario.harness()
    plain = Storyboard.model_validate(
        base.model_dump() | {"version": 1, "scenes": [item.model_dump() | {"citations": []} for item in base.scenes]}
    )
    return scenario, harness, plain


async def test_a_narration_that_copies_a_passage_is_rewritten_once() -> None:
    scenario, harness, base = await overlap_setup()
    first = copied_from(scenario.library, base)
    harness.llm.script(LlmTask.PLAN, first, reworded(first))

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.tasks[LlmTask.PLAN] == 2
    prompt = text_of(harness.llm.calls_of(LlmTask.PLAN)[1])
    assert "source_overlap" in prompt
    assert "fact1 fact2" not in prompt.split("<issues>")[1]
    stored = harness.store.storyboards[-1].content
    assert stored.scenes[0].narration.startswith("alpha0")
    assert stored.scenes[0].citations == [scenario.library.chunk_id]
    (done,) = harness.store.events_of("grounding.completed")
    assert done.payload["paraphrased"] is True
    assert done.payload["overlappingScenes"] == []
    assert harness.store.events_of("grounding.warning") == []


async def test_a_narration_that_still_copies_after_the_rewrite_warns_and_proceeds() -> None:
    scenario, harness, base = await overlap_setup()
    first = copied_from(scenario.library, base)
    harness.llm.script(LlmTask.PLAN, first, first)

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.tasks[LlmTask.PLAN] == 2
    (warning,) = harness.store.events_of("grounding.warning")
    assert warning.payload["sceneIds"] == [first.scenes[0].id]
    (done,) = harness.store.events_of("grounding.completed")
    assert done.payload["paraphrased"] is True
    assert harness.store.failure is None


async def test_a_planner_failure_during_the_rewrite_does_not_fail_the_job() -> None:
    scenario, harness, base = await overlap_setup()
    first = copied_from(scenario.library, base)
    harness.llm.script(LlmTask.PLAN, first, ModelOutputInvalidError())

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert len(harness.store.events_of("grounding.warning")) == 1
    (done,) = harness.store.events_of("grounding.completed")
    assert done.payload["paraphrased"] is False


async def test_a_card_that_fails_validation_goes_straight_to_the_fallback_without_a_model_repair() -> None:
    scenario = Scenario()
    harness = scenario.harness(rules=[broken_until_fallback(SOURCES_SCENE_ID)])

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.store.records[SOURCES_SCENE_ID].is_fallback is True
    assert harness.tasks[LlmTask.REPAIR] == 0
    (fallback,) = harness.store.events_of("scene.fallback")
    assert fallback.payload == {"sceneId": SOURCES_SCENE_ID, "reason": "repairs_exhausted"}


async def test_a_card_without_retrievable_sources_falls_back_to_the_kinetic_scene() -> None:
    scenario = Scenario()

    def drop_sources(call: LlmCall) -> None:
        if call.task is LlmTask.SCENE:
            scenario.retriever.passages.clear()

    harness = scenario.harness(before_call=drop_sources)

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    assert harness.store.records[SOURCES_SCENE_ID].is_fallback is True
    reasons = [event.payload["reason"] for event in harness.store.events_of("scene.fallback")]
    assert reasons == ["sources_unavailable"]


async def test_a_pinned_skill_that_disappeared_fails_the_job_with_a_clear_code() -> None:
    scenario = Scenario()
    scenario.router = StaticSkillRouter(scenario.selected, failure=PinnedSkillUnavailableError(scenario.skill_id))
    harness = scenario.harness()

    outcome = await harness.run()

    assert outcome is RunOutcome.FAILED
    assert harness.store.failure is not None
    assert harness.store.failure[0] == "pinned_skill_unavailable"
    assert "pinned" in harness.store.failure[1]
    assert harness.tasks[LlmTask.PLAN] == 0


async def test_pins_that_no_longer_fit_fail_the_job_with_the_reason() -> None:
    scenario = Scenario()
    scenario.router = StaticSkillRouter(scenario.selected, failure=PinnedSkillsUnfitError("pin_token_budget"))
    harness = scenario.harness()

    outcome = await harness.run()

    assert outcome is RunOutcome.FAILED
    assert harness.store.failure is not None
    assert harness.store.failure[0] == "pinned_skills_unfit"
    assert "pin_token_budget" in harness.store.failure[1]


async def test_a_pinned_skill_deleted_after_routing_fails_the_job_when_it_is_loaded_again() -> None:
    scenario = Scenario()
    scenario.users.missing.add(scenario.user_skill.summary.version_id)
    harness = scenario.harness()

    outcome = await harness.run()

    assert outcome is RunOutcome.FAILED
    assert harness.store.failure is not None
    assert harness.store.failure[0] == "pinned_skill_unavailable"


class Violating:
    name = "violating"

    async def gather(self, job: object) -> None:
        del job
        raise IsolationViolationError


async def test_an_isolation_violation_stops_the_job() -> None:
    harness = build_harness(providers=[Violating()])

    outcome = await harness.run()

    assert outcome is RunOutcome.FAILED
    assert harness.store.failure is not None
    assert harness.store.failure[0] == "context_isolation_violation"
    assert harness.tasks[LlmTask.PLAN] == 0


async def test_a_failing_provider_is_skipped_and_the_job_still_completes() -> None:
    class Exploding:
        name = "exploding"

        async def gather(self, job: object) -> None:
            del job
            raise RuntimeError("down")

    harness = build_harness(providers=[Exploding(), MemoryContextProvider(FakeMemoryRecall(memory_item("Short.")))])

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    (ready,) = harness.store.events_of("context.ready")
    assert ready.payload["memoryCount"] == 1


async def test_a_user_style_skill_supplies_the_style_tokens_of_the_composition() -> None:
    base = default_selected_skills()
    tokens = {"--mo-bg": "#102030", "--mo-text": "#f0f0f0"}
    user_style = replace(
        loaded_skill("night-blue", SkillLayer.STYLE),
        summary=replace(loaded_skill("night-blue", SkillLayer.STYLE).summary, is_user=True),
        tokens=tokens,
    )
    selected = SelectedSkills(
        style=user_style, visual=base.visual, domain=base.domain, reasons={}, pinned=frozenset({"night-blue"})
    )
    users = StaticUserSkills((uuid4(), user_style.summary, user_style))
    harness = build_harness(
        job=make_job(duration_seconds=30, style="night-blue"),
        router=StaticSkillRouter(selected),
        catalog=StaticSkillCatalog(
            SelectedSkills(style=base.style, visual=base.visual, domain=base.domain, reasons={})
        ),
        user_skills=users,
    )

    outcome = await harness.run()

    assert outcome is RunOutcome.FINISHED
    html = harness.renders.started[0][1]
    assert "--mo-bg:#102030" in html
    assert users.load_calls[0][1] == [user_style.summary.version_id]
