from enum import StrEnum
from typing import Annotated, Final

from pydantic import Field, JsonValue, StringConstraints

from evals.mcp_datasets import NextStep
from motionile.engine.ai.base import AiModel

MCP_KEY: Final = "evalMcp"
MAX_PLANNED_CALLS: Final = 12
MAX_ARGUMENTS: Final = 24
MAX_AUTHORED_SCENES: Final = 12

type ArgumentName = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class McpCallKind(StrEnum):
    TOOL_SELECTION = "tool_selection"
    BYOM_AUTHOR = "byom_author"
    BYOM_FIX = "byom_fix"


class PlannedCall(AiModel):
    tool: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    arguments: Annotated[list[ArgumentName], Field(max_length=MAX_ARGUMENTS)] = Field(default_factory=list[str])
    reason: Annotated[str, StringConstraints(max_length=400)] = ""


class ToolPlan(AiModel):
    calls: Annotated[list[PlannedCall], Field(max_length=MAX_PLANNED_CALLS)] = Field(default_factory=list[PlannedCall])
    next: NextStep
    message: Annotated[str, StringConstraints(max_length=1200)] = ""

    @property
    def tools(self) -> list[str]:
        return [call.tool for call in self.calls]


class AuthoredVideo(AiModel):
    storyboard: dict[str, JsonValue]
    scenes: Annotated[list[dict[str, JsonValue]], Field(max_length=MAX_AUTHORED_SCENES)] = Field(
        default_factory=list[dict[str, JsonValue]]
    )
