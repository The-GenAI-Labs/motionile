from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import Final
from uuid import UUID

from motionile.core.config import Settings

AUTHORIZATION_REQUEST_TTL: Final = timedelta(minutes=10)
AUTHORIZATION_CODE_TTL: Final = timedelta(seconds=60)
USED_CODE_TTL: Final = timedelta(minutes=10)
PRINCIPAL_CACHE_TTL: Final = timedelta(seconds=60)
LAST_USED_THROTTLE: Final = timedelta(minutes=1)
REFRESH_GRACE: Final = timedelta(seconds=10)
SPEND_WINDOW: Final = timedelta(hours=24)
MAX_API_KEY_LIFETIME: Final = timedelta(days=366)
REFERENCE_TYPES: Final = frozenset({"job", "publication", "publication_target"})


class UsageStatus(StrEnum):
    RESERVED = "reserved"
    COMMITTED = "committed"
    RELEASED = "released"


class RevokeReason(StrEnum):
    USER = "user"
    ADMIN = "admin"
    CLIENT = "client"
    REUSE_DETECTED = "reuse_detected"
    CLIENT_BLOCKED = "client_blocked"
    USER_SUSPENDED = "user_suspended"
    USER_DELETED = "user_deleted"
    SCOPE_CEILING = "scope_ceiling"


@dataclass(frozen=True)
class IntegrationPrincipal:
    user_id: UUID
    scopes: frozenset[str]
    grant_id: UUID | None
    api_key_id: UUID | None
    client_id: str | None
    client_name: str | None
    daily_credit_limit: int | None

    @property
    def principal_id(self) -> str:
        if self.grant_id is not None:
            return f"grant:{self.grant_id}"
        return f"api_key:{self.api_key_id}"

    def has_scopes(self, *scopes: str) -> bool:
        return set(scopes) <= self.scopes


@dataclass(frozen=True, slots=True)
class IntegrationLimits:
    default_daily_credit_limit: int
    max_daily_credit_limit: int
    max_api_keys_per_user: int
    max_clients_per_user: int

    def clamped_default(self) -> int:
        return min(self.default_daily_credit_limit, self.max_daily_credit_limit)


@dataclass(frozen=True, slots=True)
class IntegrationsConfig:
    issuer: str
    resource_url: str
    consent_url: str
    documentation_url: str
    access_token_seconds: int
    refresh_idle: timedelta
    grant_lifetime: timedelta
    verified_client_ids: frozenset[str]
    require_resource_on_refresh: bool

    @classmethod
    def from_settings(cls, settings: Settings) -> "IntegrationsConfig":
        return cls(
            issuer=settings.oauth_issuer,
            resource_url=settings.mcp.resource_url,
            consent_url=settings.oauth_consent_url,
            documentation_url=f"{settings.auth.web_origin}/integrations/mcp",
            access_token_seconds=settings.oauth_server.access_token_seconds,
            refresh_idle=timedelta(days=settings.oauth_server.refresh_idle_days),
            grant_lifetime=timedelta(days=settings.oauth_server.grant_days),
            verified_client_ids=frozenset(settings.mcp.verified_client_ids),
            require_resource_on_refresh=settings.oauth_server.require_resource_on_refresh,
        )

    @property
    def token_endpoint(self) -> str:
        return f"{self.issuer}/v1/oauth/token"

    @property
    def deny_ttl(self) -> timedelta:
        return timedelta(seconds=self.access_token_seconds + 5)
