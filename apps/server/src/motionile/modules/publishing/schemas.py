from datetime import date, datetime
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel
from motionile.modules.media import Aspect
from motionile.modules.publishing.domain import (
    AccountStatus,
    ConnectionKind,
    ContentKind,
    CountingMethod,
    Platform,
)
from motionile.modules.publishing.scopes import DEFAULT_VARIANT
from motionile.modules.publishing.spec_model import SettingName, SpecMetadata

NON_CLEARABLE_FIELDS = frozenset(
    {
        "display_name",
        "is_enabled",
        "aspects",
        "min_duration_ms",
        "max_duration_ms",
        "max_size_bytes",
        "caption_max_chars",
        "counting_method",
        "rate_limit_per_hour",
        "required_settings",
        "metadata",
    }
)
FIELD_NAME_PATTERN = r"^[a-z][a-z0-9_]{0,39}$"
MAX_CREDENTIAL_FIELDS = 8
MAX_CREDENTIAL_CHARS = 4096
MAX_SELECTED_ACCOUNTS = 25
VARIANT_PATTERN = r"^[a-z][a-z0-9_]{0,19}$"
EXTERNAL_ID_CHARS = 255

type CredentialValue = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CREDENTIAL_CHARS)
]
type CredentialName = Annotated[str, StringConstraints(pattern=FIELD_NAME_PATTERN)]
type Variant = Annotated[str, StringConstraints(strip_whitespace=True, pattern=VARIANT_PATTERN)]
type ExternalAccountId = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=EXTERNAL_ID_CHARS)
]
type DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class AccountView(ResponseModel):
    id: UUID
    platform: Platform
    account_type: str | None = None
    external_account_id: str
    handle: str | None = None
    display_name: str | None = None
    avatar_url: str | None = None
    scopes: list[str]
    status: AccountStatus
    token_expires_at: datetime | None = None
    last_validated_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime


class AccountPage(CursorPage[AccountView]):
    pass


class AccountListQuery(PageQuery):
    include_disconnected: bool = False


class ConnectWithKeyRequest(StrictModel):
    platform: Platform
    credentials: dict[CredentialName, CredentialValue] = Field(min_length=1, max_length=MAX_CREDENTIAL_FIELDS)


class OAuthStartRequest(StrictModel):
    variant: Variant = DEFAULT_VARIANT


class OAuthStartView(ResponseModel):
    authorization_url: str


class SelectionCandidateView(ResponseModel):
    external_account_id: str
    account_type: str | None = None
    handle: str | None = None
    display_name: str | None = None
    avatar_url: str | None = None


class SelectionView(ResponseModel):
    selection_id: str
    platform: Platform
    candidates: list[SelectionCandidateView]


class SelectionChoiceRequest(StrictModel):
    external_account_ids: list[ExternalAccountId] = Field(min_length=1, max_length=MAX_SELECTED_ACCOUNTS)

    @model_validator(mode="after")
    def require_unique_ids(self) -> Self:
        if len(set(self.external_account_ids)) != len(self.external_account_ids):
            raise ValueError("external_account_ids must be unique")
        return self


class SelectionResultView(ResponseModel):
    accounts: list[AccountView]


class CredentialFieldView(ResponseModel):
    name: str
    label: str
    secret: bool
    required: bool
    max_length: int
    help: str | None = None
    help_url: str | None = None


class PlatformConnectionView(ResponseModel):
    platform: Platform
    kind: ConnectionKind
    content_kind: ContentKind
    variants: list[str]
    selects_account: bool
    credential_fields: list[CredentialFieldView]


class PlatformConnectionList(ResponseModel):
    items: list[PlatformConnectionView]


class PlatformSpecView(ResponseModel):
    platform: Platform
    display_name: str
    kind: ConnectionKind
    content_kind: ContentKind
    is_enabled: bool
    aspects: list[Aspect]
    min_duration_ms: int
    max_duration_ms: int
    max_size_bytes: int
    caption_max_chars: int
    title_max_chars: int | None = None
    hashtag_max: int | None = None
    counting_method: CountingMethod
    rate_limit_per_hour: int
    rate_limit_per_day: int | None = None
    account_limit_per_day: int | None = None
    required_settings: list[str]
    api_version: str | None = None
    seed_revision: int
    version: int
    metadata: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class PlatformSpecList(ResponseModel):
    items: list[PlatformSpecView]


class PlatformSpecUpdateRequest(StrictModel):
    version: int = Field(ge=1)
    display_name: DisplayName | None = None
    is_enabled: bool | None = None
    aspects: list[Aspect] | None = Field(default=None, min_length=1, max_length=3)
    min_duration_ms: int | None = Field(default=None, ge=0)
    max_duration_ms: int | None = Field(default=None, gt=0)
    max_size_bytes: int | None = Field(default=None, gt=0)
    caption_max_chars: int | None = Field(default=None, gt=0)
    title_max_chars: int | None = Field(default=None, gt=0)
    hashtag_max: int | None = Field(default=None, ge=0)
    counting_method: CountingMethod | None = None
    rate_limit_per_hour: int | None = Field(default=None, gt=0)
    rate_limit_per_day: int | None = Field(default=None, gt=0)
    account_limit_per_day: int | None = Field(default=None, gt=0)
    required_settings: list[SettingName] | None = Field(default=None, max_length=20)
    api_version: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)] | None = None
    metadata: SpecMetadata | None = None

    @model_validator(mode="after")
    def require_a_change(self) -> Self:
        changed = self.model_fields_set - {"version"}
        if not changed:
            raise ValueError("at least one field besides version must be set")
        if any(getattr(self, name) is None for name in changed & NON_CLEARABLE_FIELDS):
            raise ValueError("these fields must not be null; only optional limits can be cleared with null")
        return self


class PublishingAvailabilityView(ResponseModel):
    platform: Platform
    available: bool


def result_date(value: date) -> str:
    return value.isoformat()
