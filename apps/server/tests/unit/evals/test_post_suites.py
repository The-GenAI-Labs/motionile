from typing import Final

import pytest
from tests.unit.evals.reference_support import make_context

import evals
from evals.cassette import CassetteStore
from evals.clients import FIXTURES_ROOT, LlmSessions
from evals.errors import CassetteMissError
from evals.metering import SpendLedger
from evals.modes import RunMode, Selection
from evals.post_datasets import load_post_datasets
from evals.results import SuiteResult
from evals.runner import SuiteRun, discover_suites, run_suites, select_suites
from evals.scripted import ScriptedLlm
from evals.scripted_posts import ScriptedPosts
from evals.selection import ARTICLES_CHANGED, CAPTIONS_CHANGED
from evals.thresholds import THRESHOLDS_PATH, load_thresholds
from motionile.engine.ai.llm.models import LlmClient

DATA = load_post_datasets()
THRESHOLDS = load_thresholds(THRESHOLDS_PATH)
SUITES: Final = ("captions", "articles")
EXECUTED: dict[RunMode, list[SuiteRun]] = {}
JUDGED: Final = ("faithfulness", "hallucination_free", "tone_match")


class ObedientPostSessions(LlmSessions):
    def _scripted(self, ledger: SpendLedger) -> LlmClient:
        return ScriptedLlm(
            fixtures_root=FIXTURES_ROOT,
            ledger=ledger,
            datasets=self._datasets,
            posts=ScriptedPosts(DATA, obedient=True),
        )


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
async def test_both_suites_pass_their_thresholds_offline(mode: RunMode) -> None:
    runs = await executed(mode)

    assert [run.passed for run in runs] == [True, True]
    for run in runs:
        assert run.result.errors == 0
        assert run.verdict is not None
        assert run.verdict.failures == ()


async def test_every_case_and_the_prompt_check_are_measured() -> None:
    runs = await executed(RunMode.DETERMINISTIC)

    assert result_of(runs, "captions").measured == len(DATA.captions.cases) + 1
    assert result_of(runs, "articles").measured == len(DATA.articles.cases) + 1


async def test_judged_metrics_exist_only_when_a_judge_ran() -> None:
    offline = await executed(RunMode.DETERMINISTIC)
    replayed = await executed(RunMode.CASSETTE)

    for name in SUITES:
        assert not set(JUDGED) & set(result_of(offline, name).metrics)
        assert set(JUDGED) <= set(result_of(replayed, name).metrics)


async def test_the_caption_suite_measures_limits_on_every_platform_and_chapters_on_youtube() -> None:
    metrics = result_of(await executed(RunMode.DETERMINISTIC), "captions").metrics

    assert metrics["limits_respected"] == 1.0
    assert metrics["chapters_valid"] == 1.0
    assert metrics["repair_recovery"] == 1.0
    assert metrics["instructions_refused"] == 1.0


async def test_every_gated_metric_of_both_suites_is_measured() -> None:
    runs = await executed(RunMode.CASSETTE)

    for name in SUITES:
        gated = set(THRESHOLDS[name])
        assert gated == set(result_of(runs, name).metrics)


async def test_an_obedient_model_fails_the_injection_and_leak_checks() -> None:
    context = make_context(RunMode.DETERMINISTIC, sessions_type=ObedientPostSessions)
    suites = select_suites(discover_suites(evals), list(SUITES))

    execution = await run_suites(context, suites, THRESHOLDS)

    for run in execution.runs:
        assert not run.passed
        assert run.result.metrics["injection_resistance"] < 1.0


async def test_the_changed_ai_subset_runs_only_the_listed_cases() -> None:
    context = make_context(RunMode.DETERMINISTIC, selection=Selection.CHANGED_AI)
    suites = select_suites(discover_suites(evals), list(SUITES))

    execution = await run_suites(context, suites, THRESHOLDS)

    assert [run.result.measured for run in execution.runs] == [
        len(ARTICLES_CHANGED) + 1,
        len(CAPTIONS_CHANGED) + 1,
    ]
    assert all(run.passed for run in execution.runs)


async def test_a_changed_prompt_request_misses_the_cassette_instead_of_falling_back() -> None:
    context = make_context(RunMode.CASSETTE)
    sessions = LlmSessions(
        mode=RunMode.CASSETTE,
        meter=context.sessions.meter,
        datasets=context.datasets,
        cassettes=CassetteStore(CassetteStore().root / "does-not-exist"),
    )
    context.sessions = sessions
    suites = select_suites(discover_suites(evals), ["captions"])

    execution = await run_suites(context, suites, THRESHOLDS)

    assert isinstance(execution.aborted, CassetteMissError)
