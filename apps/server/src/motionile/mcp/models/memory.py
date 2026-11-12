from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from motionile.mcp.models.common import UNTRUSTED, PageInfo, PageInput, ToolInput, ToolOutput

type MemoryKindChoice = Literal["preference", "fact"]


class ListMemoriesInput(PageInput):
    kind: Literal["preference", "fact", "episodic"] | None = Field(default=None, description="Only memories of a kind")


class MemoryItem(ToolOutput):
    id: str
    kind: str
    content: str
    status: str
    created_at: str
    last_used_at: str | None


class MemoryList(PageInfo):
    memories: list[MemoryItem]


class AddMemoryInput(ToolInput):
    content: Annotated[str, StringConstraints(min_length=3, max_length=500), UNTRUSTED] = Field(
        description="The exact thing the user asked Motionile to remember"
    )
    kind: MemoryKindChoice = Field(default="preference", description="preference or fact")


class AddMemoryResult(ToolOutput):
    outcome: Literal["saved", "proposed", "declined", "cancelled"]
    memory: MemoryItem | None
    review_url: str | None
