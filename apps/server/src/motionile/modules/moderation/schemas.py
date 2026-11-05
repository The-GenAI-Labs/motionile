from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import EmailStr, Field, StringConstraints

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.modules.moderation.domain import (
    ReportAction,
    ReportReason,
    ReportStatus,
    SubjectType,
    UserReportReason,
)

type Slug = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_-]{10,32}$")]
type Details = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
type Resolution = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ReportCreateRequest(StrictModel):
    share_slug: Slug = Field(description="The slug of the shared video, the last part of its /v/<slug> link")
    reason: UserReportReason
    details: Details | None = None
    email: EmailStr | None = Field(default=None, max_length=254, description="Optional address for a follow-up")


class ReportReceipt(ResponseModel):
    status: Literal["received"] = "received"


class AdminReportQuery(PageQuery):
    status: ReportStatus | None = None
    reason: ReportReason | None = None


class AdminReportSummary(ResponseModel):
    id: UUID
    subject_type: SubjectType
    source: Literal["user", "system"]
    reason: ReportReason
    status: ReportStatus
    action: ReportAction | None
    subject_user_id: UUID
    share_link_id: UUID | None
    job_id: UUID | None
    created_at: datetime
    handled_at: datetime | None


class AdminReportPage(CursorPage[AdminReportSummary]):
    pass


class ShareSubjectView(ResponseModel):
    share_link_id: UUID
    slug: str
    url: str
    job_id: UUID
    job_title: str
    voice_id: UUID | None
    voice_is_cloned: bool
    revoked_at: datetime | None
    blocked_at: datetime | None
    block_reason: str | None


class OwnerSummaryView(ResponseModel):
    id: UUID
    name: str | None
    status: str
    limited_until: datetime | None
    prior_reports: int


class AdminReportDetail(AdminReportSummary):
    details: str | None
    reporter_id: UUID | None
    reporter_email: str | None
    handled_by: UUID | None
    resolution: str | None
    share: ShareSubjectView | None
    owner: OwnerSummaryView | None


class ReportActionRequest(StrictModel):
    resolution: Resolution | None = None


class ApplyLimitsRequest(StrictModel):
    hours: int | None = Field(default=None, ge=1, le=720, description="Defaults to abuse.auto_limit_hours")
    resolution: Resolution | None = None


class AccountLimitView(ResponseModel):
    user_id: UUID
    limited_until: datetime | None


class ShareBlockView(ResponseModel):
    share_link_id: UUID
    blocked: bool
