from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import StringConstraints, model_validator

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.modules.memory.domain import MAX_CONTENT_CHARS, MemoryKind, MemorySource, MemoryStatus

type MemoryContent = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CONTENT_CHARS)
]


class MemoryView(ResponseModel):
    id: UUID
    kind: MemoryKind
    content: str
    status: MemoryStatus
    source: MemorySource
    source_ref: str | None = None
    last_used_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class MemoryPage(CursorPage[MemoryView]):
    pass


class MemoryListQuery(PageQuery):
    kind: MemoryKind | None = None
    status: MemoryStatus | None = None


class MemoryClearQuery(StrictModel):
    status: MemoryStatus | None = None


class MemoryCreateRequest(StrictModel):
    kind: MemoryKind = MemoryKind.PREFERENCE
    content: MemoryContent


class MemoryUpdateRequest(StrictModel):
    kind: MemoryKind | None = None
    content: MemoryContent | None = None

    @model_validator(mode="after")
    def require_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field must be set")
        if any(getattr(self, name) is None for name in self.model_fields_set):
            raise ValueError("fields must not be null")
        return self


class MemoryApproveRequest(StrictModel):
    content: MemoryContent | None = None


class MemoryClearedView(ResponseModel):
    deleted: int


class MemoryCountsView(ResponseModel):
    active: int
    proposed: int
    rejected: int


class MemorySummaryView(ResponseModel):
    memory_enabled: bool
    counts: MemoryCountsView
    max_per_user: int
    max_length: int
