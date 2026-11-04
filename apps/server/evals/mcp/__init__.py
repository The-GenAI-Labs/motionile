from contextlib import AsyncExitStack
from functools import partial
from typing import Final

from evals.context import SuiteContext, guarded
from evals.errors import BrowserUnavailableError
from evals.mcp.byom import open_checker, run_byom_case
from evals.mcp.descriptions import CATALOGUE_CASE, run_catalogue_case, run_description_case
from evals.mcp.selection import NAMESPACE, score_plan, selection_call
from evals.mcp_catalogue import Catalogue, load_catalogue
from evals.mcp_datasets import ByomCase, ToolSelectionCase, ensure_matches, load_mcp_dataset
from evals.mcp_outputs import ToolPlan
from evals.mcp_rubric import description_case_id
from evals.results import CaseResult, SuiteResult
from evals.selection import MCP_BYOM_CHANGED, MCP_SELECTION_CHANGED

NAME: Final = "mcp"


async def run_selection_case(context: SuiteContext, case: ToolSelectionCase, catalogue: Catalogue) -> CaseResult:
    async with context.sessions.open(NAMESPACE, case.id) as session:
        plan = (await session.llm.generate(selection_call(case, catalogue), ToolPlan)).output
    return CaseResult(case.id, score_plan(case, plan, catalogue))


async def run_byom(context: SuiteContext, cases: list[ByomCase]) -> list[CaseResult]:
    async with AsyncExitStack() as stack:
        try:
            checker = await open_checker(context, stack)
        except BrowserUnavailableError as error:
            return [CaseResult(case.id, error=error.code) for case in cases]
        return [await guarded(case.id, partial(run_byom_case, context, case, checker)) for case in cases]


def judged_tools(context: SuiteContext, catalogue: Catalogue) -> frozenset[str]:
    if not context.judged:
        return frozenset()
    return catalogue.guarded if context.changed else catalogue.names


class McpSuite:
    name = NAME

    async def run(self, context: SuiteContext) -> SuiteResult:
        catalogue = load_catalogue()
        dataset = load_mcp_dataset()
        ensure_matches(dataset, catalogue)
        selection_cases = dataset.selection_cases(MCP_SELECTION_CHANGED if context.changed else None)
        byom_cases = dataset.byom_cases(MCP_BYOM_CHANGED if context.changed else None)
        results = [
            await guarded(case.id, partial(run_selection_case, context, case, catalogue)) for case in selection_cases
        ]
        results.extend(await run_byom(context, byom_cases))
        judged = judged_tools(context, catalogue)
        results.extend(
            [
                await guarded(
                    description_case_id(card.name),
                    partial(run_description_case, context, card, catalogue, judged=card.name in judged),
                )
                for card in catalogue.cards
            ]
        )
        results.append(await guarded(CATALOGUE_CASE, partial(run_catalogue_case, catalogue)))
        return SuiteResult(NAME, tuple(results), {NAME: dataset.version, "tools": catalogue.label})


SUITE = McpSuite()
