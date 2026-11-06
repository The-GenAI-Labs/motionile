import json
from datetime import datetime
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, Field, JsonValue, StringConstraints, field_validator, model_validator

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.engine.ai.articles import sanitize_html
from motionile.engine.provenance import DisclosureMethod
from motionile.modules.media import Aspect
from motionile.modules.publishing.domain import (
    AccountStatus,
    Platform,
    PublicationStatus,
    TargetResolution,
    TargetStatus,
)
from motionile.modules.publishing.providers import ErrorClass

MAX_TARGETS = 20
MAX_MASTER_CAPTION_CHARS = 5_000
MAX_TARGET_TEXT_CHARS = 20_000
MAX_TITLE_CHARS = 300
MAX_HASHTAGS = 100
MAX_HASHTAG_CHARS = 100
MAX_SETTINGS_KEYS = 20
MAX_SETTINGS_BYTES = 8_192
MAX_SETTING_NAME_CHARS = 40
MAX_ARTICLE_BYTES = 200_000
ARTICLE_HTML_KEY = "html"
MAX_URL_CHARS = 2_048
MAX_TIMEZONE_CHARS = 64
SETTING_KEY_PATTERN = r"^[a-zA-Z][a-zA-Z0-9_]{0,39}$"


def strip_hash(value: str) -> str:
    stripped = value.lstrip("#")
    if not stripped or any(character.isspace() or character == "#" for character in stripped):
        raise ValueError("a hashtag is one word without spaces")
    return stripped


def encoded_size(value: object) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def bound_settings(value: dict[str, JsonValue]) -> dict[str, JsonValue]:
    if len(value) > MAX_SETTINGS_KEYS:
        raise ValueError(f"at most {MAX_SETTINGS_KEYS} settings are allowed")
    if encoded_size(value) > MAX_SETTINGS_BYTES:
        raise ValueError("the settings are too large")
    for key in value:
        if not 1 <= len(key) <= MAX_SETTING_NAME_CHARS or not key.replace("_", "a").isalnum():
            raise ValueError("a setting name is letters, digits and underscores")
    return value


def bound_article(value: dict[str, JsonValue] | None) -> dict[str, JsonValue] | None:
    if value is None:
        return None
    if encoded_size(value) > MAX_ARTICLE_BYTES:
        raise ValueError("the article is too large")
    markup = value.get(ARTICLE_HTML_KEY)
    if not isinstance(markup, str):
        return value
    cleaned = {**value, ARTICLE_HTML_KEY: sanitize_html(markup)}
    if encoded_size(cleaned) > MAX_ARTICLE_BYTES:
        raise ValueError("the article is too large")
    return cleaned


def known_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError("unknown time zone") from None
    return value


type Hashtag = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_HASHTAG_CHARS),
    AfterValidator(strip_hash),
]
type TargetSettings = Annotated[dict[str, JsonValue], AfterValidator(bound_settings)]
type ArticleBody = Annotated[dict[str, JsonValue] | None, AfterValidator(bound_article)]
type TimeZoneName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TIMEZONE_CHARS),
    AfterValidator(known_timezone),
]
type TargetTitle = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_TITLE_CHARS)]
type TargetCaption = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_TARGET_TEXT_CHARS)]
type MasterCaption = Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_MASTER_CAPTION_CHARS)]


class TargetInput(StrictModel):
    account_id: UUID
    aspect: Aspect | None = None
    title: TargetTitle | None = None
    caption: TargetCaption | None = None
    hashtags: list[Hashtag] = Field(default_factory=list[str], max_length=MAX_HASHTAGS)
    settings: TargetSettings = Field(default_factory=dict[str, JsonValue])
    article: ArticleBody = None


class PublicationCreateRequest(StrictModel):
    job_id: UUID
    master_caption: MasterCaption | None = None
    scheduled_at: datetime | None = None
    timezone: TimeZoneName = "UTC"
    targets: list[TargetInput] = Field(min_length=1, max_length=MAX_TARGETS)


class PublicationUpdateRequest(StrictModel):
    master_caption: MasterCaption | None = None
    scheduled_at: datetime | None = None
    timezone: TimeZoneName | None = None
    targets: list[TargetInput] | None = Field(default=None, min_length=1, max_length=MAX_TARGETS)

    @model_validator(mode="after")
    def require_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        return self


class TargetResolveRequest(StrictModel):
    outcome: Literal["published", "retry"]
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=12, max_length=MAX_URL_CHARS)] | None = None

    @field_validator("url")
    @classmethod
    def secure_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("send the public https link of the post")
        return value

    @model_validator(mode="after")
    def url_matches_outcome(self) -> Self:
        if self.outcome == "published" and self.url is None:
            raise ValueError("send the link of the published post")
        if self.outcome == "retry" and self.url is not None:
            raise ValueError("a retry takes no link")
        return self


class PublicationListQuery(PageQuery):
    status: PublicationStatus | None = None
    job_id: UUID | None = None


class AccountSummaryView(ResponseModel):
    id: UUID
    handle: str | None = None
    display_name: str | None = None
    avatar_url: str | None = None
    status: AccountStatus


class TargetDisclosureView(ResponseModel):
    required: bool
    applied: bool
    method: DisclosureMethod | None = None
    field: str | None = None
    locked: bool


class TargetView(ResponseModel):
    id: UUID
    account_id: UUID
    account: AccountSummaryView | None = None
    platform: Platform
    aspect: Aspect
    rendition_id: UUID | None = None
    title: str | None = None
    caption: str | None = None
    hashtags: list[str]
    settings: dict[str, JsonValue]
    article: dict[str, JsonValue] | None = None
    depends_on: list[UUID]
    status: TargetStatus
    external_post_id: str | None = None
    external_url: str | None = None
    attempts: int
    last_error: str | None = None
    last_error_code: str | None = None
    error_class: ErrorClass | None = None
    next_attempt_at: datetime | None = None
    unknown_since: datetime | None = None
    reconcile_attempts: int
    resolution: TargetResolution | None = None
    published_at: datetime | None = None
    credits_reserved: int
    credits_charged: int
    stage: str | None = None
    warnings: list[str]
    disclosure: TargetDisclosureView


class PublicationSummaryView(ResponseModel):
    total: int
    pending: int
    in_flight: int
    published: int
    failed: int
    unknown: int
    cancelled: int
    credits_reserved: int
    credits_charged: int


class PublicationView(ResponseModel):
    id: UUID
    job_id: UUID
    status: PublicationStatus
    master_caption: str | None = None
    scheduled_at: datetime | None = None
    timezone: str
    started_at: datetime | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    summary: PublicationSummaryView
    targets: list[TargetView]


class PublicationItemView(ResponseModel):
    id: UUID
    job_id: UUID
    status: PublicationStatus
    scheduled_at: datetime | None = None
    timezone: str
    created_at: datetime
    completed_at: datetime | None = None
    platforms: list[Platform]
    summary: PublicationSummaryView


class PublicationPage(CursorPage[PublicationItemView]):
    pass


class ValidationIssueView(ResponseModel):
    code: str
    message: str
    field: str | None = None
    severity: Literal["error", "warning"] = "error"


class TargetValidationView(ResponseModel):
    target_id: UUID
    platform: Platform
    valid: bool
    issues: list[ValidationIssueView]


class ValidationView(ResponseModel):
    valid: bool
    issues: list[ValidationIssueView]
    targets: list[TargetValidationView]


class TargetEstimateView(ResponseModel):
    target_id: UUID
    platform: Platform
    aspect: Aspect
    platform_credits: int
    rendition_credits: int
    total_credits: int
    held_credits: int
    needs_render: bool


class PublicationEstimateView(ResponseModel):
    total_credits: int
    held_credits: int
    available_credits: int
    affordable: bool
    targets: list[TargetEstimateView]
