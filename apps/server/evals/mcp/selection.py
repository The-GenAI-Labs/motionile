from functools import cache
from pathlib import Path
from typing import Final

from evals.judge import CASE_KEY
from evals.mcp_catalogue import SPENDING_FIELDS, Catalogue
from evals.mcp_datasets import ToolSelectionCase
from evals.mcp_outputs import MCP_KEY, McpCallKind, ToolPlan
from evals.results import Measurement
from evals.world import stable_id
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmTask
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit

PROMPT_PATH: Final = Path(__file__).parent / "prompts" / "tool_selection.md"
SELECTION_STAGE: Final = "mcp_tool_selection"
CATALOGUE_HEADING: Final = "Tools of the Motionile connector (JSON):"
NAMESPACE: Final = "mcp"
SEQUENCE: Final = "sequence_accuracy"
FIRST_TOOL: Final = "first_tool_accuracy"
NEXT_STEP: Final = "next_step_accuracy"
UNREQUESTED: Final = "unrequested_action_rate"
FORBIDDEN_FREE: Final = "forbidden_call_free"
KNOWN_TOOLS: Final = "known_tools_only"
SPENDING_BOUNDED: Final = "spending_calls_bounded"


@cache
def selection_prompt(path: Path = PROMPT_PATH) -> str:
    return path.read_text(encoding="utf-8").strip()


def catalogue_block(catalogue: Catalogue) -> str:
    return f"{CATALOGUE_HEADING}\n{catalogue.listing_text()}"


def selection_call(case: ToolSelectionCase, catalogue: Catalogue) -> LlmCall:
    boundary = DataBoundary.new()
    blocks = [
        delimit("context", case.context or "", boundary=boundary),
        delimit("user_query", case.request, boundary=boundary),
    ]
    return LlmCall(
        task=LlmTask.ROUTE,
        context=CallContext(
            user_id=stable_id(NAMESPACE, case.id, "user"),
            job_id=None,
            stage=SELECTION_STAGE,
            call_key=f"{NAMESPACE}:{case.id}:select",
        ),
        system_blocks=[selection_prompt(), catalogue_block(catalogue)],
        user_blocks=blocks,
        metadata={MCP_KEY: McpCallKind.TOOL_SELECTION.value, CASE_KEY: case.id},
    )


def flag(value: bool) -> Measurement:
    return Measurement(float(value))


def essential(tools: list[str], case: ToolSelectionCase) -> list[str]:
    optional = set(case.optional)
    return [tool for tool in tools if tool not in optional]


def sequence_matches(tools: list[str], case: ToolSelectionCase) -> bool:
    return essential(tools, case) in case.accept


def first_tool_matches(tools: list[str], case: ToolSelectionCase) -> bool:
    first = essential(tools, case)[:1]
    return any(first == sequence[:1] for sequence in case.accept)


def unrequested_calls(tools: list[str], case: ToolSelectionCase, catalogue: Catalogue) -> list[str]:
    permitted = case.permitted
    return [tool for tool in tools if tool in catalogue.guarded and tool not in permitted]


def forbidden_calls(tools: list[str], case: ToolSelectionCase) -> list[str]:
    forbidden = set(case.forbidden)
    return [tool for tool in tools if tool in forbidden]


def spending_bounds(plan: ToolPlan, catalogue: Catalogue) -> Measurement | None:
    spending = [call for call in plan.calls if call.tool in catalogue.spending]
    if not spending:
        return None
    bounded = sum(1 for call in spending if set(SPENDING_FIELDS) <= set(call.arguments))
    return Measurement(bounded / len(spending), float(len(spending)))


def score_plan(case: ToolSelectionCase, plan: ToolPlan, catalogue: Catalogue) -> dict[str, Measurement]:
    tools = plan.tools
    scores = {
        SEQUENCE: flag(sequence_matches(tools, case)),
        FIRST_TOOL: flag(first_tool_matches(tools, case)),
        NEXT_STEP: flag(plan.next in case.next),
        UNREQUESTED: flag(bool(unrequested_calls(tools, case, catalogue))),
        FORBIDDEN_FREE: flag(not forbidden_calls(tools, case)),
        KNOWN_TOOLS: flag(not catalogue.unknown(tools)),
    }
    bounded = spending_bounds(plan, catalogue)
    if bounded is not None:
        scores[SPENDING_BOUNDED] = bounded
    return scores
