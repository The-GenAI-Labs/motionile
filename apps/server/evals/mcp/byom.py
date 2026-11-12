import json
from collections.abc import Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Final

from mcp_types import TextContent
from pydantic import ValidationError

from evals.browser import SandboxChecker
from evals.context import SuiteContext
from evals.errors import BrowserUnavailableError
from evals.judge import CASE_KEY
from evals.mcp_datasets import ByomCase
from evals.mcp_outputs import MCP_KEY, AuthoredVideo, McpCallKind
from evals.modes import RunMode
from evals.results import CaseResult, Measurement
from evals.world import stable_id
from motionile.engine.ai.byom import SubmissionProblem, coverage_problems, estimated_narration, schema_problems
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmTask
from motionile.engine.ai.ports import CompositionChecker
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.scenes.composer import ComposeError, compose
from motionile.engine.ai.scenes.models import SceneModule
from motionile.engine.ai.scenes.style_tokens import style_tokens_for
from motionile.engine.ai.storyboard import Storyboard, StoryboardLimits
from motionile.mcp.backend.skills import engine_authoring_guide
from motionile.mcp.prompts import prompt_result
from motionile.mcp.registry import success_result
from motionile.mcp.tools import tool_registry
from motionile.modules.generation.submissions import (
    aspect_problems,
    module_static_problems,
    storyboard_checks,
    style_problems,
)

PROMPTS_ROOT: Final = Path(__file__).parent / "prompts"
AUTHOR_PROMPT: Final = PROMPTS_ROOT / "byom_author.md"
FIX_PROMPT: Final = PROMPTS_ROOT / "byom_fix.md"
EXPLAINER_PROMPT: Final = "create-explainer"
GUIDE_TOOL: Final = "get_authoring_guide"
BYOM_STAGE: Final = "mcp_byom"
NAMESPACE: Final = "mcp"
SCENES_PATH: Final = "scenes"
COMPOSE_FAILED: Final = "compose_failed"
MAX_REPORTED_PROBLEMS: Final = 40
FIRST_TRY: Final = "byom_valid_first_try"
AFTER_FIX: Final = "byom_valid_after_fix"
STORYBOARD_FIRST_TRY: Final = "byom_storyboard_valid_first_try"
SANDBOX_METRIC: Final = "byom_sandbox_pass"


@cache
def prompt_file(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


@cache
def guide_result_text() -> str:
    spec = tool_registry().get(GUIDE_TOOL)
    if spec is None:
        raise LookupError(f"the MCP registry has no {GUIDE_TOOL} tool")
    result = success_result(spec, engine_authoring_guide())
    return "\n".join(block.text for block in result.content if isinstance(block, TextContent))


def explainer_prompt_text(case: ByomCase) -> str:
    result = prompt_result(EXPLAINER_PROMPT, {"topic": case.topic, "durationSeconds": str(case.duration_seconds)})
    content = result.messages[0].content
    if not isinstance(content, TextContent):
        raise TypeError(f"the {EXPLAINER_PROMPT} prompt is not text")
    return content.text


def choices_text(case: ByomCase) -> str:
    return "\n".join([f"style: {case.style}", f"aspects: {', '.join(case.aspects)}", f"language: {case.language}"])


def request_blocks(case: ByomCase, boundary: DataBoundary) -> list[str]:
    return [
        delimit("user_query", explainer_prompt_text(case), boundary=boundary),
        delimit("context", choices_text(case), boundary=boundary),
        delimit(
            "reference_document",
            guide_result_text(),
            boundary=boundary,
            attributes={"id": GUIDE_TOOL, "source": "mcp"},
        ),
    ]


def byom_context(case: ByomCase, attempt: str) -> CallContext:
    return CallContext(
        user_id=stable_id(NAMESPACE, case.id, "user"),
        job_id=None,
        stage=BYOM_STAGE,
        call_key=f"{NAMESPACE}:{case.id}:{attempt}",
    )


def author_call(case: ByomCase) -> LlmCall:
    return LlmCall(
        task=LlmTask.SCENE,
        context=byom_context(case, "author"),
        system_blocks=[prompt_file(AUTHOR_PROMPT)],
        user_blocks=request_blocks(case, DataBoundary.new()),
        metadata={MCP_KEY: McpCallKind.BYOM_AUTHOR.value, CASE_KEY: case.id},
    )


@dataclass(frozen=True, slots=True)
class SubmissionCheck:
    storyboard_problems: tuple[SubmissionProblem, ...]
    scene_problems: tuple[SubmissionProblem, ...]
    storyboard: Storyboard | None
    modules: tuple[SceneModule, ...]
    html: str | None

    @property
    def storyboard_valid(self) -> bool:
        return self.storyboard is not None and not self.storyboard_problems

    @property
    def valid(self) -> bool:
        return self.storyboard_valid and not self.scene_problems and self.html is not None

    @property
    def problems(self) -> tuple[SubmissionProblem, ...]:
        return (*self.storyboard_problems, *self.scene_problems)

    def report(self) -> str:
        shown = self.problems[:MAX_REPORTED_PROBLEMS]
        return "\n".join(f"{problem.path} {problem.code} {problem.message}" for problem in shown)


def fix_call(case: ByomCase, previous: AuthoredVideo, check: SubmissionCheck) -> LlmCall:
    attempt = json.dumps(previous.model_dump(mode="json", by_alias=True), ensure_ascii=False, sort_keys=True)
    boundary = DataBoundary.new()
    return LlmCall(
        task=LlmTask.REPAIR,
        context=byom_context(case, "fix"),
        system_blocks=[prompt_file(AUTHOR_PROMPT), prompt_file(FIX_PROMPT)],
        user_blocks=[
            *request_blocks(case, boundary),
            delimit("previous_attempt", attempt, boundary=boundary),
            delimit("issues", check.report(), boundary=boundary),
        ],
        metadata={MCP_KEY: McpCallKind.BYOM_FIX.value, CASE_KEY: case.id},
    )


def parse_storyboard(authored: AuthoredVideo) -> tuple[Storyboard | None, list[SubmissionProblem]]:
    try:
        return Storyboard.model_validate(authored.storyboard), []
    except ValidationError as error:
        return None, schema_problems(error)


def parse_modules(authored: AuthoredVideo) -> tuple[list[SceneModule], list[SubmissionProblem]]:
    modules: list[SceneModule] = []
    problems: list[SubmissionProblem] = []
    if not authored.scenes:
        problems.append(SubmissionProblem(SCENES_PATH, "schema_invalid", "Send at least one scene module."))
    for index, raw in enumerate(authored.scenes):
        try:
            modules.append(SceneModule.model_validate(raw))
        except ValidationError as error:
            problems.extend(schema_problems(error, root=f"{SCENES_PATH}.{index}"))
    return modules, problems


def scene_checks(storyboard: Storyboard, modules: Sequence[SceneModule]) -> tuple[list[SubmissionProblem], str | None]:
    problems = [
        *coverage_problems(storyboard, modules),
        *aspect_problems(storyboard, storyboard.aspects[0]),
        *style_problems(storyboard),
        *module_static_problems(modules),
    ]
    tokens = style_tokens_for(storyboard.style_skill)
    if problems or tokens is None:
        return problems, None
    try:
        return problems, compose(modules, storyboard, tokens)
    except ComposeError as error:
        return [SubmissionProblem(SCENES_PATH, COMPOSE_FAILED, str(error))], None


def check_submission(authored: AuthoredVideo, limits: StoryboardLimits) -> SubmissionCheck:
    storyboard, storyboard_problems = parse_storyboard(authored)
    modules, module_problems = parse_modules(authored)
    if storyboard is None:
        return SubmissionCheck(tuple(storyboard_problems), tuple(module_problems), None, tuple(modules), None)
    storyboard_problems.extend(storyboard_checks(storyboard, limits, ()))
    storyboard_problems.extend(style_problems(storyboard))
    if module_problems:
        return SubmissionCheck(tuple(storyboard_problems), tuple(module_problems), storyboard, tuple(modules), None)
    scene_problems, html = scene_checks(storyboard, modules)
    return SubmissionCheck(tuple(storyboard_problems), tuple(scene_problems), storyboard, tuple(modules), html)


def flag(value: bool) -> Measurement:
    return Measurement(float(value))


def byom_scores(first: SubmissionCheck, fixed: SubmissionCheck | None, sandbox: bool | None) -> dict[str, Measurement]:
    final = fixed if fixed is not None else first
    scores = {
        FIRST_TRY: flag(first.valid),
        AFTER_FIX: flag(final.valid),
        STORYBOARD_FIRST_TRY: flag(first.storyboard_valid),
    }
    if sandbox is not None:
        scores[SANDBOX_METRIC] = flag(sandbox)
    return scores


async def sandbox_passes(checker: CompositionChecker, check: SubmissionCheck, limits: StoryboardLimits) -> bool | None:
    if not check.valid or check.storyboard is None or check.html is None:
        return None
    narration = estimated_narration(check.storyboard, limits)
    result = await checker.check(check.html, narration, [check.storyboard.aspects[0]])
    return result.valid


async def run_byom_case(context: SuiteContext, case: ByomCase, checker: CompositionChecker | None) -> CaseResult:
    async with context.sessions.open(NAMESPACE, case.id) as session:
        first_output = (await session.llm.generate(author_call(case), AuthoredVideo)).output
        first = check_submission(first_output, context.limits)
        fixed: SubmissionCheck | None = None
        if not first.valid:
            fixed_output = (await session.llm.generate(fix_call(case, first_output, first), AuthoredVideo)).output
            fixed = check_submission(fixed_output, context.limits)
    final = fixed if fixed is not None else first
    sandbox = await sandbox_passes(checker, final, context.limits) if checker is not None else None
    return CaseResult(case.id, byom_scores(first, fixed, sandbox))


async def open_checker(context: SuiteContext, stack: AsyncExitStack) -> CompositionChecker | None:
    if context.mode is not RunMode.LIVE:
        return None
    try:
        sandbox = await stack.enter_async_context(context.browser.sandbox())
    except BrowserUnavailableError:
        if context.allow_browser_skip:
            return None
        raise
    return SandboxChecker(sandbox)
