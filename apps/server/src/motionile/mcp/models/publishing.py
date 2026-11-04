from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, field_validator

from motionile.mcp.models.common import IdempotencyKey, MaxCredits, PageInfo, PageInput, ToolInput, ToolOutput

MAX_DRAFT_ACCOUNTS = 10


class ListAccountsInput(PageInput):
    pass


class AccountItem(ToolOutput):
    id: str
    platform: str
    display_name: str | None
    handle: str | None
    status: str
    usable: bool


class AccountList(PageInfo):
    accounts: list[AccountItem]
    connect_url: str


class DraftPublicationInput(ToolInput):
    video_id: UUID = Field(description="A completed video")
    account_ids: list[UUID] = Field(
        min_length=1, max_length=MAX_DRAFT_ACCOUNTS, description="Connected accounts from list_connected_accounts"
    )
    scheduled_at: datetime | None = Field(default=None, description="Post later at this time; now when omitted")
    timezone: Annotated[str, StringConstraints(min_length=1, max_length=64)] = Field(
        default="UTC", description="IANA time zone of the schedule"
    )
    tone: Annotated[str, StringConstraints(min_length=1, max_length=40)] | None = Field(
        default=None, description="Caption tone, such as friendly or formal"
    )
    instructions: Annotated[str, StringConstraints(min_length=1, max_length=500)] | None = Field(
        default=None, description="What the captions should mention"
    )

    @field_validator("account_ids")
    @classmethod
    def unique_accounts(cls, value: list[UUID]) -> list[UUID]:
        if len(set(value)) != len(value):
            raise ValueError("list each account once")
        return value


class TargetIssue(ToolOutput):
    code: str
    message: str
    severity: str


class DraftTarget(ToolOutput):
    target_id: str
    account_id: str
    platform: str
    aspect: str
    title: str | None
    caption: str | None
    hashtags: list[str]
    valid: bool
    issues: list[TargetIssue]


class PublicationEstimate(ToolOutput):
    total_credits: int
    available_credits: int
    affordable: bool


class PublicationDraft(ToolOutput):
    publication_id: str
    video_id: str
    status: str
    scheduled_at: str | None
    valid: bool
    targets: list[DraftTarget]
    estimate: PublicationEstimate
    composer_url: str
    resource_uri: str


class PublishInput(ToolInput):
    publication_id: UUID = Field(description="The draft from draft_publication")
    max_credits: MaxCredits
    idempotency_key: IdempotencyKey


class PublishResult(ToolOutput):
    publication_id: str
    outcome: Literal["publishing", "scheduled", "declined", "cancelled"]
    status: str
    scheduled_at: str | None
    credits_reserved: int
    poll_after_seconds: int | None
    web_url: str
    resource_uri: str


class GetPublicationInput(ToolInput):
    publication_id: UUID = Field(description="The publication ID")


class PublicationTargetStatus(ToolOutput):
    target_id: str
    platform: str
    status: str
    post_url: str | None
    error: str | None


class PublicationStatusView(ToolOutput):
    publication_id: str
    video_id: str
    status: str
    scheduled_at: str | None
    targets: list[PublicationTargetStatus]
    credits_reserved: int
    credits_charged: int
    terminal: bool
    poll_after_seconds: int | None
    web_url: str
    resource_uri: str


class PublishPlanTarget(ToolOutput):
    platform: str
    account: str
    title: str | None
    caption: str | None


class PublishPlan(ToolOutput):
    publication_id: str
    status: str
    scheduled_at: str | None
    timezone: str
    targets: list[PublishPlanTarget]
    credits: int
    valid: bool
