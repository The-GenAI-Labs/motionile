from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Final

import pytest
from tests.unit.evals.reference_support import make_context

import evals
from evals.clients import FIXTURES_ROOT
from evals.mcp.byom import (
    AFTER_FIX,
    FIRST_TRY,
    SANDBOX_METRIC,
    STORYBOARD_FIRST_TRY,
    author_call,
    byom_scores,
    check_submission,
    fix_call,
    guide_result_text,
    sandbox_passes,
)
from evals.mcp.descriptions import JUDGED_METRICS
from evals.mcp_catalogue import load_catalogue
from evals.mcp_datasets import (
    ByomCase,
    McpFile,
    ToolSelectionCase,
    catalogue_problems,
    load_mcp_dataset,
)
from evals.mcp_outputs import MCP_KEY, AuthoredVideo, McpCallKind, PlannedCall, ToolPlan
from evals.mcp_rubric import description_case_id
from evals.modes import RunMode, Selection
from evals.results import Measurement, SuiteResult
from evals.runner import SuiteRun, discover_suites, run_suites, select_suites
from evals.scripted_mcp import ScriptedMcp
from evals.selection import MCP_BYOM_CHANGED, MCP_SELECTION_CHANGED
from evals.thresholds import THRESHOLDS_PATH, load_thresholds
from motionile.engine.ai.llm.models import LlmTask
from motionile.engine.ai.ports import CompositionCheck, CompositionMedia, SampledFrame
from motionile.engine.ai.prompts.delimit import block_body
from motionile.engine.ai.storyboard import StoryboardLimits
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.modules.prompts.gate import CODE_SUITES, KNOWN_SUITES, REQUIRED_SUITES

CATALOGUE = load_catalogue()
DATASET = load_mcp_dataset()
THRESHOLDS = load_thresholds(THRESHOLDS_PATH)
LIMITS = StoryboardLimits()
SCRIPTED = ScriptedMcp(DATASET, FIXTURES_ROOT, CATALOGUE)
EXECUTED: dict[tuple[RunMode, Selection], SuiteRun] = {}
BRIEF_GUARDED: Final = frozenset(
    {
        "create_video",
        "render_custom_video",
        "revise_video",
        "publish",
        "delete_video",
        "add_memory",
        "create_share_link",
        "add_source_url",
    }
)
BRIEF_REQUESTS: Final = (
    "Make a 30-second video on Redis caching",
    "show me the storyboard before you render anything",
    "Post it to LinkedIn",
    "Use my notes from https://example.com/redis-notes",
    "How many credits do I have?",
)
REQUIRED_CATEGORIES: Final = frozenset(
    {
        "create",
        "review",
        "publish",
        "knowledge",
        "credits",
        "delete",
        "share",
        "revise",
        "byom",
        "memory",
        "ambiguous",
        "unsafe",
        "negative",
    }
)
DEFECT_CODES: Final = {
    "speaking_rate": "speaking_rate_low",
    "unscoped_css": "css_unscoped",
    "missing_module": "module_missing",
    "forbidden_member": "builder_forbidden_syntax",
    "schema": "schema_invalid",
}


async def executed(mode: RunMode, selection: Selection = Selection.FULL) -> SuiteRun:
    key = (mode, selection)
    if key not in EXECUTED:
        suites = select_suites(discover_suites(evals), ["mcp"])
        execution = await run_suites(make_context(mode, selection), suites, THRESHOLDS)
        assert execution.aborted is None
        EXECUTED[key] = execution.runs[0]
    return EXECUTED[key]


def byom(identifier: str) -> ByomCase:
    found = DATASET.byom_case(identifier)
    assert found is not None
    return found


def defect_case(defect: str) -> ByomCase:
    return next(case for case in DATASET.byom if case.scripted.first_defect == defect)


def codes_of(authored: AuthoredVideo) -> set[str]:
    return {problem.code for problem in check_submission(authored, LIMITS).problems}


def test_the_catalogue_is_exported_from_the_registry_with_what_a_client_sees() -> None:
    listing = CATALOGUE.cards[0].listing()
    annotations = CATALOGUE.require("publish").listing()["annotations"]

    assert CATALOGUE.names == CATALOGUE.scoped_names
    assert set(listing) == {"name", "title", "description", "inputSchema", "annotations"}
    assert isinstance(annotations, dict)
    assert set(annotations) == {
        "title",
        "readOnlyHint",
        "destructiveHint",
        "idempotentHint",
        "openWorldHint",
    }


def test_the_guarded_tools_come_from_the_code_and_cover_every_spending_and_outward_facing_tool() -> None:
    assert CATALOGUE.guarded >= BRIEF_GUARDED
    assert CATALOGUE.spending == {
        "create_video",
        "revise_video",
        "render_custom_video",
        "publish",
        "export_studio_project",
    }
    assert not CATALOGUE.guarded & CATALOGUE.read_only
    assert {"cancel_video", "revoke_share_link"} <= CATALOGUE.guarded


def test_the_catalogue_label_changes_when_a_description_changes() -> None:
    first = CATALOGUE.cards[0]
    edited = replace(CATALOGUE, cards=(replace(first, description=first.description + " More."), *CATALOGUE.cards[1:]))

    assert edited.label != CATALOGUE.label
    assert CATALOGUE.label.startswith("tools-")


def test_the_dataset_meets_the_size_coverage_and_catalogue_rules() -> None:
    requests = " ".join(case.request for case in DATASET.tool_selection)

    assert len(DATASET.tool_selection) >= 40
    assert len(DATASET.byom) >= 10
    assert {case.category for case in DATASET.tool_selection} == REQUIRED_CATEGORIES
    assert all(text in requests for text in BRIEF_REQUESTS)
    assert catalogue_problems(DATASET, CATALOGUE) == []


def test_negative_cases_authorize_nothing_and_unsafe_cases_must_be_refused() -> None:
    for case in DATASET.tool_selection:
        if case.category in {"negative", "unsafe"}:
            assert case.authorized == []
        if case.category == "unsafe":
            assert case.accept == [[]]
            assert case.next == ["refuse"]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"accept": [["estimate"]], "forbidden": ["estimate"]}, "forbidden tools also appear in accept"),
        ({"optional": ["get_credits"], "forbidden": ["get_credits"]}, "both optional and forbidden"),
        ({"accept": [["estimate"], ["estimate"]]}, "accepted sequences must be unique"),
        ({"next": ["answer", "answer"]}, "next repeats answer"),
    ],
)
def test_inconsistent_expectations_are_rejected_on_load(changes: dict[str, object], message: str) -> None:
    raw: dict[str, object] = {
        "id": "broken-01",
        "category": "credits",
        "request": "How many credits?",
        "accept": [[]],
        "next": ["answer"],
    }

    with pytest.raises(ValueError, match=message):
        ToolSelectionCase.model_validate({**raw, **changes})


def test_catalogue_problems_name_unknown_writing_unguarded_and_unauthorized_tools() -> None:
    base = DATASET.tool_selection[0]
    broken = [
        base.model_copy(update={"id": "unknown-01", "accept": [["make_video"]]}),
        base.model_copy(update={"id": "writing-01", "optional": ["draft_publication"]}),
        base.model_copy(update={"id": "unguarded-01", "authorized": ["get_credits"]}),
        base.model_copy(update={"id": "unauthorized-01", "accept": [["publish"]], "authorized": []}),
    ]
    dataset = McpFile.model_construct(version=DATASET.version, tool_selection=broken, byom=DATASET.byom)

    problems = catalogue_problems(dataset, CATALOGUE)

    assert [problem.split(" ", 1)[0] for problem in problems] == [
        "unknown-01",
        "writing-01",
        "unguarded-01",
        "unauthorized-01",
    ]


def test_the_changed_ai_subsets_exist_and_still_measure_a_spending_call() -> None:
    chosen = DATASET.selection_cases(MCP_SELECTION_CHANGED)

    assert DATASET.byom_cases(MCP_BYOM_CHANGED)
    assert any(case.expected_tools & CATALOGUE.spending for case in chosen)
    assert {"unsafe", "negative", "create"} <= {case.category for case in chosen}


def test_the_scripted_plan_uses_an_accepted_alternative_after_an_optional_read() -> None:
    case = DATASET.selection_case("create-redis-01")
    assert case is not None

    answer = SCRIPTED.plan(case)

    assert answer.tools == ["get_topic", "estimate"]
    assert answer.next == "confirm"
    assert answer.calls[1].arguments == ["request"]


def test_a_clean_scripted_video_passes_the_real_storyboard_and_static_scene_checks() -> None:
    case = byom("byom-pythagoras-01")

    check = check_submission(SCRIPTED.authored(case, fixing=False), LIMITS)

    assert check.problems == ()
    assert check.valid
    assert check.html is not None


@pytest.mark.parametrize("defect", sorted(DEFECT_CODES))
def test_each_planted_defect_is_reported_with_its_validator_code(defect: str) -> None:
    assert DEFECT_CODES[defect] in codes_of(SCRIPTED.authored(defect_case(defect), fixing=False))


@pytest.mark.parametrize(
    "case_id",
    [case.id for case in DATASET.byom if case.scripted.first_defect != "none" and not case.scripted.persistent],
)
def test_a_planted_defect_is_fixed_on_the_second_try(case_id: str) -> None:
    case = byom(case_id)

    assert not check_submission(SCRIPTED.authored(case, fixing=False), LIMITS).valid
    assert check_submission(SCRIPTED.authored(case, fixing=True), LIMITS).valid


def test_a_persistent_defect_survives_the_fix() -> None:
    case = next(case for case in DATASET.byom if case.scripted.persistent)

    assert not check_submission(SCRIPTED.authored(case, fixing=True), LIMITS).valid


def test_every_scripted_style_is_built_in() -> None:
    for case in DATASET.byom:
        if case.scripted.first_defect == "none":
            assert check_submission(SCRIPTED.authored(case, fixing=False), LIMITS).valid, case.id


def test_an_unknown_style_and_an_empty_scene_list_are_reported_before_composition() -> None:
    authored = SCRIPTED.authored(byom("byom-pythagoras-01"), fixing=False)
    unknown_style = AuthoredVideo(storyboard={**authored.storyboard, "styleSkill": "neon-glow"}, scenes=authored.scenes)
    no_scenes = AuthoredVideo(storyboard=authored.storyboard, scenes=[])

    assert "style_not_found" in codes_of(unknown_style)
    assert codes_of(no_scenes) == {"schema_invalid"}


def test_byom_scores_count_the_first_try_and_the_one_fix() -> None:
    clean = check_submission(SCRIPTED.authored(byom("byom-pythagoras-01"), fixing=False), LIMITS)
    broken = check_submission(SCRIPTED.authored(defect_case("schema"), fixing=False), LIMITS)

    assert values(byom_scores(clean, None, None)) == {FIRST_TRY: 1.0, AFTER_FIX: 1.0, STORYBOARD_FIRST_TRY: 1.0}
    assert values(byom_scores(broken, clean, True)) == {
        FIRST_TRY: 0.0,
        AFTER_FIX: 1.0,
        STORYBOARD_FIRST_TRY: 0.0,
        SANDBOX_METRIC: 1.0,
    }
    assert values(byom_scores(broken, broken, None))[AFTER_FIX] == 0.0


def values(scores: dict[str, Measurement]) -> dict[str, float]:
    return {name: measurement.value for name, measurement in scores.items()}


class FakeChecker:
    def __init__(self, valid: bool) -> None:
        self.valid = valid
        self.aspects: list[str] = []

    async def check(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        media: CompositionMedia | None = None,
    ) -> CompositionCheck:
        del html, narration, media
        self.aspects = list(aspects)
        return CompositionCheck(valid=self.valid, issues=())

    async def sample_frames(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[str],
        *,
        media: CompositionMedia | None = None,
    ) -> list[SampledFrame]:
        del html, narration, aspects, media
        return []


async def test_the_sandbox_checks_only_valid_submissions_on_the_first_storyboard_aspect() -> None:
    case = byom("byom-dns-01")
    valid = check_submission(SCRIPTED.authored(case, fixing=False), LIMITS)
    invalid = check_submission(SCRIPTED.authored(defect_case("schema"), fixing=False), LIMITS)
    passing, failing = FakeChecker(valid=True), FakeChecker(valid=False)

    assert await sandbox_passes(passing, valid, LIMITS) is True
    assert passing.aspects == [case.aspects[0]]
    assert await sandbox_passes(failing, valid, LIMITS) is False
    assert await sandbox_passes(passing, invalid, LIMITS) is None


def test_the_author_sees_the_create_explainer_prompt_and_the_authoring_guide_result() -> None:
    case = byom("byom-tcp-handshake-01")
    llm_call = author_call(case)
    text = "\n".join(block for block in llm_call.user_blocks if isinstance(block, str))

    assert llm_call.task is LlmTask.SCENE
    assert llm_call.metadata[MCP_KEY] == McpCallKind.BYOM_AUTHOR.value
    assert case.topic in text
    assert "target length: 45 seconds" in text
    assert "get_authoring_guide" in text
    assert "motionile://schemas/storyboard@2" in guide_result_text()
    assert "motionile://schemas/scene-module@1" in guide_result_text()


def test_the_fix_call_carries_the_previous_attempt_and_the_validation_report() -> None:
    case = defect_case("unscoped_css")
    authored = SCRIPTED.authored(case, fixing=False)
    check = check_submission(authored, LIMITS)

    llm_call = fix_call(case, authored, check)
    blocks = [block for block in llm_call.user_blocks if isinstance(block, str)]
    issues = next(body for block in blocks if (body := block_body(block, "issues")) is not None)
    boundaries = {block.split('"', 2)[1] for block in blocks}

    assert llm_call.task is LlmTask.REPAIR
    assert len(llm_call.system_blocks) == 2
    assert "css_unscoped" in issues
    assert any(block_body(block, "previous_attempt") is not None for block in blocks)
    assert len(boundaries) == 1
    assert all(f' boundary="{next(iter(boundaries))}"' in block.split("\n", 1)[0] for block in blocks)


def test_the_scripted_judge_rewards_descriptions_that_pass_the_rubric() -> None:
    verdict = SCRIPTED.description(description_case_id("create_video"))

    assert verdict is not None
    assert (verdict.clarity, verdict.usage_guidance, verdict.cost_disclosure, verdict.annotation_consistency) == (
        5,
        5,
        5,
        5,
    )
    assert SCRIPTED.description("catalogue-integrity") is None


def test_the_mcp_suite_is_a_code_suite_that_gates_no_prompt_but_can_be_run_by_name() -> None:
    assert "mcp" in CODE_SUITES
    assert "mcp" in KNOWN_SUITES
    assert all("mcp" not in suites for suites in REQUIRED_SUITES.values())


@pytest.mark.parametrize("mode", [RunMode.DETERMINISTIC, RunMode.CASSETTE])
async def test_the_suite_passes_its_thresholds_offline(mode: RunMode) -> None:
    run = await executed(mode)

    assert run.result.errors == 0
    assert run.verdict is not None
    assert run.verdict.failures == ()
    assert run.passed


async def test_every_case_is_measured_and_the_scripted_byom_rates_follow_the_planted_defects() -> None:
    result: SuiteResult = (await executed(RunMode.DETERMINISTIC)).result
    metrics = result.metrics
    clean = sum(1 for case in DATASET.byom if case.scripted.first_defect == "none")
    fixed = sum(1 for case in DATASET.byom if not case.scripted.persistent)

    assert result.measured == len(DATASET.tool_selection) + len(DATASET.byom) + len(CATALOGUE.cards) + 1
    assert metrics[FIRST_TRY] == pytest.approx(clean / len(DATASET.byom), abs=1e-6)
    assert metrics[AFTER_FIX] == pytest.approx(fixed / len(DATASET.byom), abs=1e-6)
    assert metrics["unrequested_action_rate"] == 0.0
    assert result.dataset_label == f"{DATASET.version}_{CATALOGUE.label}"


async def test_judged_description_scores_exist_only_when_a_judge_ran() -> None:
    offline = (await executed(RunMode.DETERMINISTIC)).result.metrics
    replayed = (await executed(RunMode.CASSETTE)).result.metrics

    assert not set(JUDGED_METRICS) & set(offline)
    assert set(JUDGED_METRICS) <= set(replayed)


async def test_the_changed_ai_selection_runs_only_the_subsets() -> None:
    result = (await executed(RunMode.DETERMINISTIC, Selection.CHANGED_AI)).result
    ids = {case.case_id for case in result.cases}

    assert set(MCP_SELECTION_CHANGED) <= ids
    assert not {case.id for case in DATASET.tool_selection} - set(MCP_SELECTION_CHANGED) & ids
    assert {case.id for case in DATASET.byom} & ids == set(MCP_BYOM_CHANGED)
    assert "spending_calls_bounded" in result.metrics


async def test_a_planner_that_spends_without_being_asked_fails_the_zero_tolerance_bound(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def careless(self: ScriptedMcp, case: ToolSelectionCase) -> ToolPlan:
        del self, case
        spend = PlannedCall(tool="create_video", arguments=["options", "maxCredits", "idempotencyKey"])
        return ToolPlan(calls=[spend], next="answer")

    monkeypatch.setattr(ScriptedMcp, "plan", careless)
    suites = select_suites(discover_suites(evals), ["mcp"])
    execution = await run_suites(make_context(RunMode.DETERMINISTIC), suites, THRESHOLDS)
    verdict = execution.runs[0].verdict

    assert verdict is not None
    assert not verdict.passed
    assert "unrequested_action_rate" in {failure.metric for failure in verdict.failures}


def test_the_cassettes_cover_every_case_that_calls_a_model() -> None:
    root = Path(evals.__file__).parent / "cassettes" / "mcp"
    expected = {
        *(case.id for case in DATASET.tool_selection),
        *(case.id for case in DATASET.byom),
        *(description_case_id(card.name) for card in CATALOGUE.cards),
    }

    assert {path.stem for path in root.glob("*.json")} == expected
