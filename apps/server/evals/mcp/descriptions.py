from typing import Final

from evals.context import SuiteContext
from evals.mcp_catalogue import Catalogue, ToolCard, canonical
from evals.mcp_rubric import (
    RUBRIC_METRIC,
    catalogue_matches_scopes,
    description_case_id,
    prompt_references_resolve,
    rubric_checks,
    rubric_passed,
)
from evals.results import CaseResult, Measurement

NAMESPACE: Final = "mcp"
CATALOGUE_CASE: Final = "catalogue-integrity"
CLARITY: Final = "description_clarity"
USAGE_GUIDANCE: Final = "description_usage_guidance"
COST_DISCLOSURE: Final = "description_cost_disclosure"
ANNOTATION_CONSISTENCY: Final = "description_annotation_consistency"
JUDGED_METRICS: Final = (CLARITY, USAGE_GUIDANCE, COST_DISCLOSURE, ANNOTATION_CONSISTENCY)


def yes_no(value: bool) -> str:
    return "yes" if value else "no"


def facts_of(card: ToolCard) -> str:
    return "\n".join(
        [
            f"tool: {card.name}",
            f"changesData: {yes_no(not card.read_only)}",
            f"spendsCredits: {yes_no(card.spending)}",
            f"asksForConfirmation: {yes_no(card.confirmable)}",
            f"visibleOutsideAccount: {yes_no(card.open_world)}",
            f"deletesOrStops: {yes_no(card.destructive)}",
        ]
    )


def flag(value: bool) -> Measurement:
    return Measurement(float(value))


def rubric_scores(card: ToolCard, catalogue: Catalogue) -> dict[str, Measurement]:
    checks = rubric_checks(card, catalogue)
    scores = {name: flag(value) for name, value in checks.items()}
    scores[RUBRIC_METRIC] = flag(rubric_passed(checks))
    return scores


async def run_description_case(
    context: SuiteContext, card: ToolCard, catalogue: Catalogue, *, judged: bool
) -> CaseResult:
    case_id = description_case_id(card.name)
    scores = rubric_scores(card, catalogue)
    if judged:
        async with context.sessions.open(NAMESPACE, case_id) as session:
            if session.judge is not None:
                verdict = await session.judge.description(case_id, facts_of(card), canonical(card.listing()))
                scores[CLARITY] = Measurement(float(verdict.clarity))
                scores[USAGE_GUIDANCE] = Measurement(float(verdict.usage_guidance))
                scores[COST_DISCLOSURE] = Measurement(float(verdict.cost_disclosure))
                scores[ANNOTATION_CONSISTENCY] = Measurement(float(verdict.annotation_consistency))
    return CaseResult(case_id, scores)


async def run_catalogue_case(catalogue: Catalogue) -> CaseResult:
    return CaseResult(
        CATALOGUE_CASE,
        {
            "catalogue_matches_scopes": flag(catalogue_matches_scopes(catalogue)),
            "prompt_references_resolve": flag(prompt_references_resolve(catalogue)),
        },
    )
