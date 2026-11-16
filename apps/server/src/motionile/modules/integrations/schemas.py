from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, field_validator

from motionile.core.schemas import CursorPage, PageQuery, ResponseModel, StrictModel

MAX_DAILY_CREDIT_LIMIT_VALUE = 1_000_000

type ScopeName = Literal[
    "catalog:read",
    "skills:read",
    "videos:read",
    "videos:create",
    "videos:manage",
    "credits:read",
    "knowledge:read",
    "knowledge:write",
    "memory:read",
    "memory:write",
    "publishing:read",
    "publishing:write",
    "studio:read",
    "studio:write",
]
type RegistrationTypeName = Literal["dynamic", "metadata_document", "manual"]
type AuthMethodName = Literal["none", "client_secret_post", "client_secret_basic"]
type ClientAuthMethodName = Literal["none", "client_secret_post", "client_secret_basic", "private_key_jwt"]
DEFAULT_MANUAL_AUTH_METHOD: AuthMethodName = "client_secret_basic"
type DailyCreditLimit = Annotated[int, Field(ge=0, le=MAX_DAILY_CREDIT_LIMIT_VALUE)]
type ScopeList = Annotated[list[ScopeName], Field(min_length=1, max_length=14)]


def unique_scopes(value: list[ScopeName]) -> list[ScopeName]:
    if len(set(value)) != len(value):
        raise ValueError("scopes must be unique")
    return value


class ScopeView(ResponseModel):
    scope: str
    label: str
    description: str
    spends_credits: bool
    writes: bool
    preselected: bool


class ConsentClientView(ResponseModel):
    name: str
    client_id: str
    client_host: str | None = Field(description="Host of the client ID when it is a metadata document URL")
    redirect_host: str
    redirect_uri: str
    verified: bool
    registration_type: RegistrationTypeName
    client_uri: str | None
    localhost_only: bool = Field(description="True when the client only redirects to this device")


class DailyLimitBounds(ResponseModel):
    default: int
    maximum: int


class ExistingGrantView(ResponseModel):
    id: UUID
    scopes: list[str]
    daily_credit_limit: int
    connected_at: datetime


class ConsentRequestView(ResponseModel):
    request_id: str
    client: ConsentClientView
    scopes: list[ScopeView]
    daily_credit_limit: DailyLimitBounds
    existing_grant: ExistingGrantView | None
    expires_at: datetime


class ConsentApproveRequest(StrictModel):
    scopes: ScopeList
    daily_credit_limit: DailyCreditLimit

    @field_validator("scopes")
    @classmethod
    def validate_unique(cls, value: list[ScopeName]) -> list[ScopeName]:
        return unique_scopes(value)


class ConsentRedirectView(ResponseModel):
    redirect_url: str


class GrantView(ResponseModel):
    id: UUID
    client_name: str
    client_id: str
    client_host: str | None
    verified: bool
    scopes: list[str]
    daily_credit_limit: int
    connected_at: datetime
    last_used_at: datetime | None
    expires_at: datetime


class GrantPage(CursorPage[GrantView]):
    pass


class GrantUpdateRequest(StrictModel):
    daily_credit_limit: DailyCreditLimit


class ApiKeyView(ResponseModel):
    id: UUID
    name: str
    prefix: str
    scopes: list[str]
    daily_credit_limit: int | None = Field(description="Null means the default daily limit applies")
    last_used_at: datetime | None
    expires_at: datetime | None
    expired: bool
    created_at: datetime


class ApiKeyPage(CursorPage[ApiKeyView]):
    pass


class ApiKeyCreateRequest(StrictModel):
    name: str = Field(min_length=1, max_length=64)
    scopes: ScopeList
    expires_at: AwareDatetime | None = None
    daily_credit_limit: DailyCreditLimit | None = None

    @field_validator("scopes")
    @classmethod
    def validate_unique(cls, value: list[ScopeName]) -> list[ScopeName]:
        return unique_scopes(value)


class ApiKeyCreatedView(ResponseModel):
    api_key: ApiKeyView
    key: str = Field(description="The full key. It is shown only in this response.")


class IntegrationsPageQuery(PageQuery):
    pass


class AdminClientQuery(PageQuery):
    query: str | None = Field(default=None, min_length=1, max_length=200)
    registration_type: RegistrationTypeName | None = None
    verified: bool | None = None
    blocked: bool | None = None


class AdminClientView(ResponseModel):
    id: UUID
    client_id: str
    name: str
    registration_type: RegistrationTypeName
    token_endpoint_auth_method: ClientAuthMethodName
    jwks_uri: str | None = Field(description="Where a private_key_jwt client publishes its signing keys")
    allowed_scopes: list[str] | None = Field(
        description="The scope ceiling every grant of this client is capped by; null allows every scope"
    )
    redirect_uris: list[str]
    client_uri: str | None
    verified: bool
    blocked_at: datetime | None
    block_reason: str | None
    live_grants: int
    last_used_at: datetime | None
    created_at: datetime


class AdminClientPage(CursorPage[AdminClientView]):
    pass


class ClientBlockRequest(StrictModel):
    reason: str = Field(min_length=1, max_length=500)


class ClientScopesRequest(StrictModel):
    allowed_scopes: ScopeList | None = Field(
        description="The scopes this client may ever be granted; null removes the ceiling"
    )
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("allowed_scopes")
    @classmethod
    def validate_unique(cls, value: list[ScopeName] | None) -> list[ScopeName] | None:
        return unique_scopes(value) if value is not None else None


class ClientScopesView(ResponseModel):
    client: AdminClientView
    narrowed_grants: int = Field(description="Live grants that lost the scopes above the new ceiling")
    revoked_grants: int = Field(description="Live grants revoked because no scope of theirs is left")


class ManualClientCreateRequest(StrictModel):
    name: str = Field(min_length=1, max_length=200)
    redirect_uris: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=2048)]], Field(min_length=1, max_length=20)
    ]
    token_endpoint_auth_method: AuthMethodName = DEFAULT_MANUAL_AUTH_METHOD
    client_uri: str | None = Field(default=None, min_length=1, max_length=2048)
    logo_uri: str | None = Field(default=None, min_length=1, max_length=2048)
    verified: bool = True
    allowed_scopes: ScopeList | None = Field(
        default=None, description="The scope ceiling of the client; every scope when omitted"
    )

    @field_validator("allowed_scopes")
    @classmethod
    def validate_unique(cls, value: list[ScopeName] | None) -> list[ScopeName] | None:
        return unique_scopes(value) if value is not None else None


class ManualClientCreatedView(ResponseModel):
    client: AdminClientView
    client_secret: str | None = Field(description="Shown only in this response; null for public clients")
