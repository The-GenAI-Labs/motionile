from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import EmailStr, Field

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel


class SuppressionView(ResponseModel):
    id: UUID
    email: str
    reason: Literal["bounce", "complaint", "manual"]
    source_event: str | None
    created_by: UUID | None
    created_at: datetime
    updated_at: datetime


class SuppressionPage(CursorPage[SuppressionView]):
    pass


class SuppressionQuery(PageQuery):
    search: str | None = Field(default=None, min_length=1, max_length=254)


class SuppressionCreateRequest(StrictModel):
    email: EmailStr = Field(max_length=254)
    note: str | None = Field(default=None, min_length=1, max_length=500)


class SesWebhookResponse(ResponseModel):
    outcome: Literal["processed", "duplicate", "confirmed", "ignored"]
