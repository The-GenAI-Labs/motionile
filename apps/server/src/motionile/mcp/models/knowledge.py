from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from motionile.mcp.models.common import PageInfo, PageInput, ToolInput, ToolOutput

type SourceStatusFilter = Literal["pending", "fetching", "processing", "ready", "failed"]


class ListSourcesInput(PageInput):
    status: SourceStatusFilter | None = Field(default=None, description="Only sources in this status")


class SourceItem(ToolOutput):
    id: str
    kind: str
    title: str | None
    uri: str | None
    status: str
    error_code: str | None
    chunk_count: int
    fetched_at: str | None
    created_at: str


class SourceList(PageInfo):
    sources: list[SourceItem]


class GetSourceInput(ToolInput):
    source_id: UUID = Field(description="The source ID from list_sources or add_source_url")


class AddSourceUrlInput(ToolInput):
    url: Annotated[str, StringConstraints(min_length=10, max_length=2048, pattern=r"^https?://\S+$")] = Field(
        description="A public web page to read, such as https://example.com/article"
    )
