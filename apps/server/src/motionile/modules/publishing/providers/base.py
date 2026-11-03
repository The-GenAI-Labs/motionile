from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import ClassVar, Protocol
from uuid import UUID

from pydantic import SecretStr

from motionile.core.http.safe_client import SafeResponse
from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.providers.errors import (
    ClassifiedError,
    ErrorClassification,
    ErrorRule,
    Stage,
)

type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None

DEFAULT_VARIANT = "default"


class PostState(StrEnum):
    PUBLISHED = "published"
    PROCESSING = "processing"
    NOT_FOUND = "not_found"
    FAILED = "failed"


class ProviderHttp(Protocol):
    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
        max_bytes: int | None = None,
    ) -> SafeResponse: ...

    async def post_form(
        self, url: str, data: Mapping[str, str], *, headers: Mapping[str, str] | None = None
    ) -> SafeResponse: ...

    def pinned(self, host: str) -> "ProviderHttp": ...


class MediaStream(Protocol):
    def open(self, offset: int = 0) -> AsyncIterator[bytes]: ...


class CheckpointSink(Protocol):
    async def save(self, handle: "UploadHandle") -> None: ...


@dataclass(frozen=True, slots=True)
class ClientCredentials:
    client_id: str
    client_secret: SecretStr = field(repr=False)


@dataclass(frozen=True, slots=True)
class CredentialField:
    name: str
    label: str
    secret: bool = True
    required: bool = True
    max_length: int = 2048
    help: str | None = None
    help_url: str | None = None


@dataclass(frozen=True, slots=True)
class ProviderDescriptor:
    platform: Platform
    kind: ConnectionKind
    allowed_hosts: tuple[str, ...] | None
    uses_pkce: bool = False
    variants: tuple[str, ...] = (DEFAULT_VARIANT,)
    credential_fields: tuple[CredentialField, ...] = ()
    selects_account: bool = False
    revocable: bool = False


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    platform: Platform
    client: ClientCredentials | None = None
    redirect_uri: str | None = None
    api_version: str | None = None
    login_config_id: str | None = None
    audited: bool = False
    pull_url_ttl: timedelta = timedelta(hours=1)


@dataclass(frozen=True, slots=True, repr=False)
class TokenSet:
    access_token: SecretStr
    refresh_token: SecretStr | None = None
    expires_at: datetime | None = None
    scopes: tuple[str, ...] = ()
    extra: Mapping[str, str] = field(default_factory=dict[str, str])

    def __repr__(self) -> str:
        return "TokenSet(<redacted>)"


@dataclass(frozen=True, slots=True)
class AccountIdentity:
    external_id: str
    handle: str | None = None
    display_name: str | None = None
    avatar_url: str | None = None
    account_type: str | None = None
    metadata: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    provider_user_id: str | None = None


@dataclass(frozen=True, slots=True)
class AccountDraft:
    identity: AccountIdentity
    tokens: TokenSet


@dataclass(frozen=True, slots=True)
class AuthorizationRequest:
    state: str
    redirect_uri: str
    scopes: tuple[str, ...]
    variant: str = DEFAULT_VARIANT
    code_challenge: str | None = None


@dataclass(frozen=True, slots=True)
class ConnectRequest:
    variant: str = DEFAULT_VARIANT
    scopes: tuple[str, ...] = ()
    code: str | None = None
    redirect_uri: str | None = None
    code_verifier: SecretStr | None = None
    credentials: Mapping[str, SecretStr] = field(default_factory=dict[str, SecretStr])


@dataclass(frozen=True, slots=True)
class ConnectResult:
    accounts: tuple[AccountDraft, ...]


@dataclass(frozen=True, slots=True)
class AccountContext:
    account_id: UUID
    external_account_id: str
    tokens: TokenSet
    account_type: str | None = None
    handle: str | None = None
    scopes: tuple[str, ...] = ()
    metadata: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])


@dataclass(frozen=True, slots=True)
class ValidationResult:
    identity: AccountIdentity
    scopes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ProviderLimits:
    max_duration_ms: int | None = None
    max_size_bytes: int | None = None
    remaining_posts: int | None = None
    resets_at: datetime | None = None
    privacy_options: tuple[str, ...] = ()
    details: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])


@dataclass(frozen=True, slots=True)
class MediaSource:
    content_type: str
    size_bytes: int
    stream: MediaStream | None = None
    signed_url: str | None = None
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None


@dataclass(frozen=True, slots=True)
class PublishRequest:
    target_id: UUID
    title: str | None = None
    caption: str | None = None
    hashtags: tuple[str, ...] = ()
    video: MediaSource | None = None
    thumbnail: MediaSource | None = None
    subtitles: bytes | None = None
    settings: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    article: Mapping[str, JsonValue] | None = None
    embed_url: str | None = None
    canonical_url: str | None = None


@dataclass(frozen=True, slots=True)
class UploadHandle:
    state: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    bytes_sent: int = 0
    completed: bool = False

    def to_state(self) -> dict[str, JsonValue]:
        return {"state": dict(self.state), "bytesSent": self.bytes_sent, "completed": self.completed}

    @classmethod
    def from_state(cls, value: Mapping[str, JsonValue]) -> "UploadHandle":
        raw_state = value.get("state")
        raw_sent = value.get("bytesSent")
        return cls(
            state=dict(raw_state) if isinstance(raw_state, dict) else {},
            bytes_sent=raw_sent if isinstance(raw_sent, int) and not isinstance(raw_sent, bool) else 0,
            completed=value.get("completed") is True,
        )


@dataclass(frozen=True, slots=True)
class PublishResult:
    external_post_id: str
    external_url: str | None = None
    state: Mapping[str, JsonValue] = field(default_factory=dict[str, JsonValue])


@dataclass(frozen=True, slots=True)
class StatusQuery:
    window_start: datetime
    window_end: datetime
    external_post_id: str | None = None
    title: str | None = None
    caption: str | None = None
    handle: UploadHandle | None = None


@dataclass(frozen=True, slots=True)
class StatusResult:
    state: PostState
    external_post_id: str | None = None
    external_url: str | None = None
    detail: str | None = None


class PublisherProvider(ABC):
    descriptor: ProviderDescriptor
    error_rules: ClassVar[tuple[ErrorRule, ...]] = ()

    def __init__(self, config: ProviderConfig, http: ProviderHttp) -> None:
        self.config = config
        self.http = http
        self._classification = ErrorClassification(self.error_rules)

    @abstractmethod
    async def connect(self, request: ConnectRequest) -> ConnectResult: ...

    @abstractmethod
    async def refresh(self, context: AccountContext) -> TokenSet: ...

    @abstractmethod
    async def validate(self, context: AccountContext) -> ValidationResult: ...

    @abstractmethod
    async def publish(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest
    ) -> PublishResult: ...

    @abstractmethod
    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult: ...

    async def limits(self, context: AccountContext) -> ProviderLimits:
        del context
        return ProviderLimits()

    async def prepare(self, context: AccountContext, request: PublishRequest) -> UploadHandle:
        del context, request
        return UploadHandle()

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        del context, request, sink
        return UploadHandle(state=handle.state, bytes_sent=handle.bytes_sent, completed=True)

    async def revoke(self, context: AccountContext) -> None:
        del context

    def classify_error(self, error: Exception, stage: Stage) -> ClassifiedError:
        del stage
        return self._classification.classify(error)


class OAuthPublisherProvider(PublisherProvider, ABC):
    @abstractmethod
    def authorization_url(self, request: AuthorizationRequest) -> str: ...
