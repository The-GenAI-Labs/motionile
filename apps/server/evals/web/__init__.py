from datetime import date
from functools import partial
from typing import Final

from evals.capture import RecordingGateway
from evals.context import SuiteContext, guarded
from evals.harness import JobIdentity, JobReferences, make_job
from evals.reference_datasets import WebCase
from evals.reference_metrics import flag
from evals.results import CaseResult, Measurement, SuiteResult
from evals.selection import WEB_CHANGED
from evals.world import stable_id
from motionile.engine.ai.llm.models import LlmClient
from motionile.engine.ai.ports import ContextProvider, PromptStore
from motionile.engine.ai.references import WebSearchContextProvider
from motionile.engine.ai.search.decide import SearchNeedClassifier

NAME: Final = "web"
PROBE_SECONDS: Final = 30
PATH_BY_DECISION: Final = {
    "forced": "mode",
    "disabled": "mode",
    "heuristic_yes": "heuristic",
    "heuristic_no": "heuristic",
    "model_yes": "classifier",
    "model_no": "classifier",
    "model_unavailable": "classifier",
    "search_failed": "mode",
}


def provider_for(gateway: RecordingGateway, today: date, classifier: SearchNeedClassifier | None) -> ContextProvider:
    return WebSearchContextProvider(gateway, classifier, today=lambda: today)


async def decide(case: WebCase, today: date, llm: LlmClient | None, prompts: PromptStore) -> tuple[bool, str | None]:
    job = make_job(
        query=case.query,
        duration_seconds=PROBE_SECONDS,
        aspects=["16:9"],
        identity=JobIdentity(stable_id(NAME, case.id, "job"), stable_id(NAME, case.id, "user")),
        references=JobReferences(web_search=case.mode),
    )
    gateway = RecordingGateway()
    classifier = SearchNeedClassifier(llm, prompts) if llm is not None else None
    section = await provider_for(gateway, today, classifier).gather(job)
    decision = section.contribution.web_decision if section is not None and section.contribution else None
    return bool(gateway.calls), decision


def scores_of(case: WebCase, searched: bool, decision: str | None) -> dict[str, Measurement]:
    correct = searched == (case.expected == "search")
    path = PATH_BY_DECISION.get(decision or "", "unknown")
    scores = {"search_decision_accuracy": flag(correct), "decision_path_as_expected": flag(path == case.path)}
    if case.mode == "auto" and case.expected == "search":
        scores["recency_recall"] = flag(searched)
    if case.mode == "auto" and case.expected == "skip":
        scores["timeless_skip_rate"] = flag(not searched)
    if case.path == "heuristic":
        scores["heuristic_decision_accuracy"] = flag(correct)
    if case.path == "classifier":
        scores["classifier_decision_accuracy"] = flag(correct)
    if case.mode != "auto":
        scores["mode_override_respected"] = flag(correct)
    return scores


async def run_case(context: SuiteContext, case: WebCase) -> CaseResult:
    today = date.fromisoformat(context.references.web.today)
    if case.path != "classifier":
        searched, decision = await decide(case, today, None, context.prompts)
        return CaseResult(case.id, scores_of(case, searched, decision))
    async with context.sessions.open(NAME, case.id) as session:
        searched, decision = await decide(case, today, session.llm, context.prompts)
    return CaseResult(case.id, scores_of(case, searched, decision))


class WebSuite:
    name = NAME

    async def run(self, context: SuiteContext) -> SuiteResult:
        identifiers = WEB_CHANGED if context.changed else None
        results = [
            await guarded(case.id, partial(run_case, context, case))
            for case in context.references.web_cases(identifiers)
        ]
        return SuiteResult(NAME, tuple(results), {"web": context.references.web.version})


SUITE = WebSuite()
