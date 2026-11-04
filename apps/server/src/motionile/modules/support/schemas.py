from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import EmailStr, Field, StringConstraints

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel

type ContactStatus = Literal["new", "handled", "spam"]
type Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
type Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
type Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


class ContactCreateRequest(StrictModel):
    name: Name
    email: EmailStr = Field(max_length=254)
    subject: Subject
    body: Body


class ContactReceipt(ResponseModel):
    status: Literal["received"] = "received"


class ContactMessageQuery(PageQuery):
    status: ContactStatus | None = None


class ContactMessageSummary(ResponseModel):
    id: UUID
    name: str
    email: str
    subject: str
    status: ContactStatus
    user_id: UUID | None
    created_at: datetime
    handled_at: datetime | None


class ContactMessagePage(CursorPage[ContactMessageSummary]):
    pass


class ContactMessageDetail(ContactMessageSummary):
    body: str
    handled_by: UUID | None
    ip: str | None
    user_agent: str | None


class ContactStatusRequest(StrictModel):
    status: Literal["handled", "spam"]
