from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.modules.media import Aspect
from motionile.modules.publishing.domain import (
    Platform,
    PublicationStatus,
    TargetResolution,
    TargetStatus,
)
from motionile.modules.publishing.providers import ErrorClass
from motionile.modules.publishing.publication_schemas import PublicationSummaryView

MAX_STATISTICS_DAYS = 365
DEFAULT_STATISTICS_DAYS = 30


class AdminPublicationQuery(PageQuery):
    status: PublicationStatus | None = None
    platform: Platform | None = None
    problem: Literal["failed", "unknown"] | None = None
    user_id: UUID | None = None


class StatisticsQuery(StrictModel):
    days: int = Field(default=DEFAULT_STATISTICS_DAYS, ge=1, le=MAX_STATISTICS_DAYS)


class AdminPublicationItem(ResponseModel):
    id: UUID
    user_id: UUID
    job_id: UUID
    status: PublicationStatus
    platforms: list[Platform]
    summary: PublicationSummaryView
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None


class AdminPublicationPage(CursorPage[AdminPublicationItem]):
    pass


class AdminTargetView(ResponseModel):
    id: UUID
    account_id: UUID
    platform: Platform
    aspect: Aspect
    status: TargetStatus
    stage: str | None = None
    warnings: list[str]
    depends_on: list[UUID]
    attempts: int
    reconcile_attempts: int
    error_class: ErrorClass | None = None
    last_error_code: str | None = None
    last_error: str | None = None
    external_post_id: str | None = None
    external_url: str | None = None
    next_attempt_at: datetime | None = None
    last_attempt_at: datetime | None = None
    unknown_since: datetime | None = None
    resolution: TargetResolution | None = None
    published_at: datetime | None = None
    credits_reserved: int
    credits_charged: int


class AdminPublicationView(ResponseModel):
    id: UUID
    user_id: UUID
    job_id: UUID
    status: PublicationStatus
    scheduled_at: datetime | None = None
    timezone: str
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None
    summary: PublicationSummaryView
    targets: list[AdminTargetView]


class PlatformStatistics(ResponseModel):
    platform: Platform
    total: int
    published: int
    failed: int
    unknown: int
    cancelled: int
    success_rate: float | None = None
    average_seconds_to_publish: float | None = None
    credits_charged: int
    credits_uncollected: int


class StatisticsView(ResponseModel):
    since: datetime
    days: int
    platforms: list[PlatformStatistics]
    total_targets: int
    total_credits_charged: int
    total_credits_uncollected: int
