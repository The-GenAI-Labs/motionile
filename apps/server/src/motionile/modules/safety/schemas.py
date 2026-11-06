from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.engine.safety import (
    CheckType,
    Decision,
    FailClosedSwitches,
    InjectionModelId,
    ModerationThresholds,
    SubjectType,
)

type ReviewStatus = Literal["open", "approved", "rejected"]
type Notes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
type SettingVersion = Annotated[int, Field(ge=1, le=2_147_483_647)]


class SafetyReviewQuery(PageQuery):
    status: ReviewStatus | None = None
    check: CheckType | None = None
    subject_type: SubjectType | None = None


class SafetyReviewSummary(ResponseModel):
    id: UUID
    status: ReviewStatus
    check: CheckType
    decision: Decision
    subject_type: SubjectType
    subject_id: UUID | None
    user_id: UUID | None
    job_id: UUID | None
    reason_code: str | None
    top_category: str | None
    is_restricted: bool
    created_at: datetime
    resolved_at: datetime | None


class SafetyReviewPage(CursorPage[SafetyReviewSummary]):
    pass


class SafetyHistoryItem(ResponseModel):
    id: UUID
    check: CheckType
    decision: Decision
    subject_type: SubjectType
    reason_code: str | None
    created_at: datetime


class SafetyUserView(ResponseModel):
    id: UUID
    flagged_last_90_days: int
    history: list[SafetyHistoryItem]


class SafetyReviewDetail(SafetyReviewSummary):
    provider: str
    model: str | None
    category_scores: dict[str, float]
    excerpt: str | None = Field(
        description="At most 200 characters of the checked text; never set for restricted reviews"
    )
    request_id: str | None
    reviewer_id: UUID | None
    notes: str | None
    legal_hold_until: datetime | None
    user: SafetyUserView | None


class ReviewResolutionRequest(StrictModel):
    notes: Notes | None = None


class SafetyStatisticsQuery(StrictModel):
    days: int = Field(default=7, ge=1, le=90)


class CheckDecisionCount(ResponseModel):
    check: CheckType
    decision: Decision
    count: int


class CategoryDecisionCount(ResponseModel):
    category: str
    decision: Decision
    count: int


class SafetyStatistics(ResponseModel):
    since: datetime
    until: datetime
    checks: list[CheckDecisionCount]
    categories: list[CategoryDecisionCount]
    open_reviews: int
    unavailable: int


class FailClosedView(StrictModel):
    moderation: bool
    injection: bool
    child_safety: bool
    malware: bool
    likeness: bool

    @classmethod
    def of(cls, switches: FailClosedSwitches) -> Self:
        return cls.model_validate(switches.model_dump())

    def switches(self) -> FailClosedSwitches:
        return FailClosedSwitches.model_validate(self.model_dump(by_alias=False))


class SafetySettingVersions(ResponseModel):
    thresholds: int
    fail_closed: int
    injection_model: int
    injection_threshold_milli: int
    review_hold_hours: int


class SafetyProvidersView(ResponseModel):
    moderation: str
    moderation_model: str
    child_safety: str
    child_safety_configured: bool


class SafetySettingsView(ResponseModel):
    thresholds: ModerationThresholds
    fail_closed: FailClosedView
    injection_model: InjectionModelId
    injection_threshold_milli: int
    review_hold_hours: int
    locked_checks: list[CheckType] = Field(description="Checks that always fail closed in this environment")
    versions: SafetySettingVersions
    providers: SafetyProvidersView


class ThresholdsUpdate(StrictModel):
    value: ModerationThresholds
    version: SettingVersion


class FailClosedUpdate(StrictModel):
    value: FailClosedView
    version: SettingVersion


class InjectionModelUpdate(StrictModel):
    value: InjectionModelId
    version: SettingVersion


class InjectionThresholdUpdate(StrictModel):
    value: int = Field(ge=500, le=1000)
    version: SettingVersion


class ReviewHoldUpdate(StrictModel):
    value: int = Field(ge=1, le=720)
    version: SettingVersion


class SafetySettingsUpdate(StrictModel):
    thresholds: ThresholdsUpdate | None = None
    fail_closed: FailClosedUpdate | None = None
    injection_model: InjectionModelUpdate | None = None
    injection_threshold_milli: InjectionThresholdUpdate | None = None
    review_hold_hours: ReviewHoldUpdate | None = None

    @model_validator(mode="after")
    def changes_something(self) -> Self:
        if all(getattr(self, name) is None for name in type(self).model_fields):
            raise ValueError("send at least one setting to change")
        return self
