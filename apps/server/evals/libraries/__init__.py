from functools import partial
from typing import TYPE_CHECKING, Final

from evals.context import SuiteContext, guarded
from evals.errors import BrowserUnavailableError
from evals.libraries.runs import LibraryBench, library_scores, run_library_case, sandbox_bench
from evals.library_datasets import LibraryCase, load_libraries_dataset
from evals.modes import RunMode
from evals.results import CaseResult, SuiteResult
from motionile.engine.render.runtime.components import load_component_catalog

if TYPE_CHECKING:
    from motionile.engine.render.sandbox import RenderSandbox

NAME: Final = "libraries"
SKIP_REASON: Final = "chromium_unavailable"
LIBRARIES_CHANGED: Final = ("three-d-phone-01", "chart-sales-01", "icon-tests-01", "plain-recipe-01")


async def run_case(context: SuiteContext, bench: LibraryBench, case: LibraryCase) -> CaseResult:
    artifacts = await run_library_case(context, bench, case)
    return CaseResult(case.id, library_scores(artifacts, load_component_catalog()))


async def run_cases(context: SuiteContext, sandbox: "RenderSandbox", cases: list[LibraryCase]) -> list[CaseResult]:
    return [await guarded(case.id, partial(run_case, context, sandbox_bench(sandbox), case)) for case in cases]


class LibrariesSuite:
    name = NAME

    async def run(self, context: SuiteContext) -> SuiteResult:
        dataset = load_libraries_dataset()
        cases = dataset.library_cases(LIBRARIES_CHANGED if context.changed else None)
        versions = {NAME: dataset.version}
        try:
            async with context.browser.sandbox() as sandbox:
                results = await run_cases(context, sandbox, cases)
        except BrowserUnavailableError:
            if context.mode is not RunMode.DETERMINISTIC or not context.allow_browser_skip:
                raise
            return SuiteResult(NAME, tuple(CaseResult(case.id, skipped=SKIP_REASON) for case in cases), versions)
        return SuiteResult(NAME, tuple(results), versions)


SUITE = LibrariesSuite()
