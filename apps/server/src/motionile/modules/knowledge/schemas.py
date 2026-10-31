from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.modules.knowledge.domain import MAX_URI_LENGTH, SourceStatus

MAX_PREVIEW_CHUNKS = 20
MAX_PREVIEW_OFFSET = 100_000
MAX_TITLE_FIELD = 200

type SourceUrl = Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=MAX_URI_LENGTH)]
type UploadTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TITLE_FIELD)]


class AddUrlRequest(StrictModel):
    url: SourceUrl


class UploadFields(StrictModel):
    title: UploadTitle | None = None


class SourceListQuery(PageQuery):
    kind: Literal["url", "document"] | None = None
    status: SourceStatus | None = None


class PreviewQuery(StrictModel):
    offset: int = Field(default=0, ge=0, le=MAX_PREVIEW_OFFSET)
    limit: int = Field(default=5, ge=1, le=MAX_PREVIEW_CHUNKS)


class SourceView(ResponseModel):
    id: UUID
    kind: Literal["url", "document"]
    title: str | None
    uri: str | None
    status: SourceStatus
    error_code: str | None
    error: str | None
    content_type: str | None
    byte_size: int | None
    chunk_count: int
    token_count: int
    fetched_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SourcePage(CursorPage[SourceView]):
    pass


class ChunkPreview(ResponseModel):
    position: int
    heading: str | None
    text: str
    token_count: int
    flagged: bool


class SourcePreview(ResponseModel):
    source_id: UUID
    total_chunks: int
    offset: int
    items: list[ChunkPreview]
    next_offset: int | None
