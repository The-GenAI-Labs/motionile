from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.pagination import Cursor
from motionile.modules.audit import AuditContext, AuditEvent
from motionile.modules.integrations.domain import IntegrationLimits
from motionile.modules.integrations.models import ApiKey, IntegrationUsage, McpClient, McpGrant, McpRefreshToken

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[UUID]]


@dataclass(frozen=True, slots=True)
class GrantRecord:
    grant: McpGrant
    client: McpClient
    user_status: str


@dataclass(frozen=True, slots=True)
class ApiKeyRecord:
    key: ApiKey
    user_status: str


@dataclass(frozen=True, slots=True)
class ClientFilter:
    query: str | None = None
    registration_type: str | None = None
    verified: bool | None = None
    blocked: bool | None = None


@dataclass(frozen=True, slots=True)
class ClientRow:
    client: McpClient
    live_grants: int


@dataclass(frozen=True, slots=True)
class UsageReservation:
    user_id: UUID
    grant_id: UUID | None
    api_key_id: UUID | None
    tool: str
    reference_type: str
    reference_id: UUID
    credits: int
    now: datetime


@dataclass(frozen=True, slots=True)
class RetentionCutoffs:
    refresh_tokens: datetime
    grants: datetime
    api_keys: datetime
    dynamic_clients: datetime
    usage: datetime


@dataclass(frozen=True, slots=True)
class RetentionResult:
    refresh_tokens: int
    grants: int
    api_keys: int
    dynamic_clients: int
    usage: int


class IntegrationsStore(Protocol):
    async def client_by_client_id(self, client_id: str, *, lock: bool = False) -> McpClient | None: ...

    async def client(self, client_pk: UUID, *, lock: bool = False) -> McpClient | None: ...

    async def add_client(self, client: McpClient) -> None: ...

    async def client_page(self, filters: ClientFilter, cursor: Cursor | None, limit: int) -> list[ClientRow]: ...

    async def live_grant_counts(self, client_pks: list[UUID]) -> dict[UUID, int]: ...

    async def grant(self, grant_id: UUID, *, lock: bool = False) -> McpGrant | None: ...

    async def owned_grant(self, user_id: UUID, grant_id: UUID, *, lock: bool = False) -> McpGrant | None: ...

    async def live_grant(self, user_id: UUID, client_pk: UUID, *, lock: bool = False) -> McpGrant | None: ...

    async def grant_record(self, grant_id: UUID) -> GrantRecord | None: ...

    async def grant_page(
        self, user_id: UUID, now: datetime, cursor: Cursor | None, limit: int
    ) -> list[tuple[McpGrant, McpClient]]: ...

    async def live_grant_count(self, user_id: UUID, now: datetime) -> int: ...

    async def live_client_grants(self, client_pk: UUID, *, lock: bool = False) -> list[McpGrant]: ...

    async def add_grant(self, grant: McpGrant) -> None: ...

    async def revoke_grant(self, grant_id: UUID, reason: str, now: datetime) -> bool: ...

    async def revoke_client_grants(self, client_pk: UUID, reason: str, now: datetime) -> list[UUID]: ...

    async def revoke_user_grants(self, user_id: UUID, reason: str, now: datetime) -> list[UUID]: ...

    async def revoke_grant_tokens(self, grant_id: UUID, now: datetime) -> None: ...

    async def refresh_token(self, digest: bytes, *, lock: bool = False) -> McpRefreshToken | None: ...

    async def add_refresh_token(self, token: McpRefreshToken) -> None: ...

    async def api_key_record(self, digest: bytes) -> ApiKeyRecord | None: ...

    async def owned_api_key(self, user_id: UUID, key_id: UUID, *, lock: bool = False) -> ApiKey | None: ...

    async def api_key(self, key_id: UUID, *, lock: bool = False) -> ApiKey | None: ...

    async def api_key_page(self, user_id: UUID, cursor: Cursor | None, limit: int) -> list[ApiKey]: ...

    async def live_api_key_count(self, user_id: UUID, now: datetime) -> int: ...

    async def add_api_key(self, key: ApiKey) -> None: ...

    async def revoke_api_key(self, key_id: UUID, now: datetime) -> bool: ...

    async def revoke_user_api_keys(self, user_id: UUID, now: datetime) -> list[bytes]: ...

    async def touch_grant(self, grant_id: UUID, now: datetime) -> None: ...

    async def touch_client(self, client_pk: UUID, now: datetime) -> None: ...

    async def touch_api_key(self, key_id: UUID, now: datetime) -> None: ...

    async def user_status(self, user_id: UUID) -> str | None: ...

    async def spent_since(
        self,
        *,
        grant_id: UUID | None,
        api_key_id: UUID | None,
        since: datetime,
        exclude: tuple[str, UUID] | None,
    ) -> int: ...

    async def reserve_usage(self, reservation: UsageReservation) -> None: ...

    async def usage(self, reference_type: str, reference_id: UUID) -> IntegrationUsage | None: ...

    async def settle_usage(
        self, reference_type: str, reference_id: UUID, *, charged: int | None, released: bool
    ) -> bool: ...

    async def reduce_usage(self, reference_type: str, reference_id: UUID, *, by: int) -> None: ...

    async def user_grants(self, user_id: UUID) -> list[tuple[McpGrant, McpClient]]: ...

    async def user_api_keys(self, user_id: UUID) -> list[ApiKey]: ...

    async def delete_user_data(self, user_id: UUID) -> None: ...

    async def purge(self, cutoffs: RetentionCutoffs) -> RetentionResult: ...


type StoreFactory = Callable[[AsyncSession], IntegrationsStore]


class LimitsReader(Protocol):
    async def limits(self, session: AsyncSession) -> IntegrationLimits: ...
