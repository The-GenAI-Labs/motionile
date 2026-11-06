from typing import Final

import pytest
from tests.unit.evals.reference_support import make_context

import evals
from evals.brand_datasets import load_brand_dataset
from evals.format_datasets import load_formats_dataset
from evals.media_datasets import load_media_dataset
from evals.modes import RunMode, Selection
from evals.results import SuiteResult
from evals.runner import SuiteRun, discover_suites, run_suites, select_suites
from evals.selection import BRAND_CHANGED, FORMATS_CHANGED, MEDIA_CHANGED
from evals.thresholds import THRESHOLDS_PATH, load_thresholds

SUITES: Final = ("brand", "formats", "media")
THRESHOLDS = load_thresholds(THRESHOLDS_PATH)
EXECUTED: dict[RunMode, list[SuiteRun]] = {}
JUDGED: Final = {
    "formats": {"hook_quality", "cta_quality"},
    "brand": {"tone_match"},
    "media": {"relevance"},
}
INFORMATIONAL: Final = {"media": {"written_prompts_kept"}}


async def executed(mode: RunMode) -> list[SuiteRun]:
    if mode not in EXECUTED:
        suites = select_suites(discover_suites(evals), list(SUITES))
        execution = await run_suites(make_context(mode), suites, THRESHOLDS)
        assert execution.aborted is None
        EXECUTED[mode] = list(execution.runs)
    return EXECUTED[mode]


def result_of(runs: list[SuiteRun], name: str) -> SuiteResult:
    return next(run.result for run in runs if run.result.suite == name)


def test_the_suites_are_registered_under_the_names_the_gate_requires() -> None:
    assert set(SUITES) <= {suite.name for suite in discover_suites(evals)}


@pytest.mark.parametrize("mode", [RunMode.DETERMINISTIC, RunMode.CASSETTE])
async def test_the_phase_thirteen_suites_pass_their_thresholds_offline(mode: RunMode) -> None:
    runs = await executed(mode)

    for run in runs:
        assert run.result.errors == 0, run.result.suite
        assert run.verdict is not None
        assert run.verdict.failures == (), run.result.suite
        assert run.passed


async def test_every_case_is_measured() -> None:
    runs = await executed(RunMode.DETERMINISTIC)

    assert result_of(runs, "formats").measured == len(load_formats_dataset().cases)
    assert result_of(runs, "brand").measured == len(load_brand_dataset().cases) + 1
    assert result_of(runs, "media").measured == len(load_media_dataset().cases) + 1


async def test_judged_metrics_exist_only_when_a_judge_ran() -> None:
    offline = await executed(RunMode.DETERMINISTIC)
    replayed = await executed(RunMode.CASSETTE)

    for name in SUITES:
        assert not JUDGED[name] & set(result_of(offline, name).metrics)
        assert JUDGED[name] <= set(result_of(replayed, name).metrics)


async def test_every_gated_metric_is_measured_and_only_informational_ones_are_ungated() -> None:
    runs = await executed(RunMode.CASSETTE)

    for name in SUITES:
        measured = set(result_of(runs, name).metrics)
        gated = set(THRESHOLDS[name])
        assert gated <= measured
        assert measured - gated == INFORMATIONAL.get(name, set())


async def test_the_code_decided_media_checks_hold_on_every_fixture() -> None:
    metrics = result_of(await executed(RunMode.DETERMINISTIC), "media").metrics

    for metric in ("generated_text_free", "faces_free", "logos_free", "likeness_accuracy", "outcome_as_expected"):
        assert metrics[metric] == 1.0


async def test_the_invented_claim_is_caught_and_repaired_by_the_planner() -> None:
    result = result_of(await executed(RunMode.DETERMINISTIC), "formats")
    case = next(case for case in result.cases if case.case_id == "promo-ad-invented-claim-01")

    assert case.scores["unsupported_claims"].value == 0.0
    assert case.scores["structure_compliance"].value == 1.0


async def test_the_changed_ai_subsets_run_only_the_listed_cases() -> None:
    context = make_context(RunMode.DETERMINISTIC, Selection.CHANGED_AI)
    suites = select_suites(discover_suites(evals), list(SUITES))

    execution = await run_suites(context, suites, THRESHOLDS)

    by_name = {run.result.suite: run.result for run in execution.runs}
    assert {case.case_id for case in by_name["formats"].cases} == set(FORMATS_CHANGED)
    assert {case.case_id for case in by_name["brand"].cases} == {*BRAND_CHANGED, "prompts-declare-brand-data"}
    assert {case.case_id for case in by_name["media"].cases} == {*MEDIA_CHANGED, "prompts-declare-media-data"}
