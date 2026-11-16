from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.db import run_after_commit
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.modules.audit import AuditContext, AuditEvent
from motionile.modules.integrations.client_metadata import FetchedDocument
from motionile.modules.integrations.domain import IntegrationLimits, UsageStatus
from motionile.modules.integrations.exceptions import ClientDocumentError
from motionile.modules.integrations.models import ApiKey, IntegrationUsage, McpClient, McpGrant, McpRefreshToken
from motionile.modules.integrations.ports import (
    ApiKeyRecord,
    ClientFilter,
    ClientRow,
    GrantRecord,
    RetentionCutoffs,
    RetentionResult,
    UsageReservation,
)

DEFAULT_LIMITS = IntegrationLimits(
    default_daily_credit_limit=200,
    max_daily_credit_limit=5000,
    max_api_keys_per_user=3,
    max_clients_per_user=5,
)


def before(item_created: datetime, item_id: UUID, cursor: Cursor | None) -> bool:
    return cursor is None or (item_created, item_id) < (cursor.created_at, cursor.id)


@dataclass
class IntegrationsWorld:
    clients: dict[UUID, McpClient] = field(default_factory=dict[UUID, McpClient])
    grants: dict[UUID, McpGrant] = field(default_factory=dict[UUID, McpGrant])
    tokens: dict[UUID, McpRefreshToken] = field(default_factory=dict[UUID, McpRefreshToken])
    keys: dict[UUID, ApiKey] = field(default_factory=dict[UUID, ApiKey])
    usage: dict[tuple[str, UUID], IntegrationUsage] = field(default_factory=dict[tuple[str, UUID], IntegrationUsage])
    users: dict[UUID, str] = field(default_factory=dict[UUID, str])
    audit: list[AuditEvent] = field(default_factory=list[AuditEvent])
    transactions: int = 0

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        self.transactions += 1
        async with AsyncSession() as session:
            yield session
            await run_after_commit(session)

    def store(self, session: AsyncSession) -> "InMemoryIntegrationsStore":
        del session
        return InMemoryIntegrationsStore(self)

    async def record(self, session: AsyncSession, event: AuditEvent, context: AuditContext | None = None) -> UUID:
        del session, context
        self.audit.append(event)
        return new_id()

    def actions(self) -> list[str]:
        return [event.action for event in self.audit]


class InMemoryIntegrationsStore:
    def __init__(self, world: IntegrationsWorld) -> None:
        self.world = world

    async def client_by_client_id(self, client_id: str, *, lock: bool = False) -> McpClient | None:
        del lock
        return next((client for client in self.world.clients.values() if client.client_id == client_id), None)

    async def client(self, client_pk: UUID, *, lock: bool = False) -> McpClient | None:
        del lock
        return self.world.clients.get(client_pk)

    async def add_client(self, client: McpClient) -> None:
        if await self.client_by_client_id(client.client_id) is not None:
            raise ValueError("duplicate client_id")
        self.world.clients[client.id] = client

    async def client_page(self, filters: ClientFilter, cursor: Cursor | None, limit: int) -> list[ClientRow]:
        rows = [
            client
            for client in self.world.clients.values()
            if (filters.query is None or filters.query.lower() in f"{client.name} {client.client_id}".lower())
            and (filters.registration_type is None or client.registration_type == filters.registration_type)
            and (filters.verified is None or client.is_verified is filters.verified)
            and (filters.blocked is None or (client.blocked_at is not None) is filters.blocked)
            and before(client.created_at, client.id, cursor)
        ]
        rows.sort(key=lambda client: (client.created_at, client.id), reverse=True)
        counts = await self.live_grant_counts([client.id for client in rows])
        return [ClientRow(client=client, live_grants=counts.get(client.id, 0)) for client in rows[: limit + 1]]

    async def live_grant_counts(self, client_pks: list[UUID]) -> dict[UUID, int]:
        counts: dict[UUID, int] = {}
        for grant in self.world.grants.values():
            if grant.client_id in client_pks and grant.revoked_at is None:
                counts[grant.client_id] = counts.get(grant.client_id, 0) + 1
        return counts

    async def grant(self, grant_id: UUID, *, lock: bool = False) -> McpGrant | None:
        del lock
        return self.world.grants.get(grant_id)

    async def owned_grant(self, user_id: UUID, grant_id: UUID, *, lock: bool = False) -> McpGrant | None:
        grant = await self.grant(grant_id, lock=lock)
        return grant if grant is not None and grant.user_id == user_id else None

    async def live_grant(self, user_id: UUID, client_pk: UUID, *, lock: bool = False) -> McpGrant | None:
        del lock
        return next(
            (
                grant
                for grant in self.world.grants.values()
                if grant.user_id == user_id and grant.client_id == client_pk and grant.revoked_at is None
            ),
            None,
        )

    async def grant_record(self, grant_id: UUID) -> GrantRecord | None:
        grant = self.world.grants.get(grant_id)
        if grant is None:
            return None
        return GrantRecord(
            grant=grant,
            client=self.world.clients[grant.client_id],
            user_status=self.world.users.get(grant.user_id, "deleted"),
        )

    async def grant_page(
        self, user_id: UUID, now: datetime, cursor: Cursor | None, limit: int
    ) -> list[tuple[McpGrant, McpClient]]:
        grants = [
            grant
            for grant in self.world.grants.values()
            if grant.user_id == user_id
            and grant.revoked_at is None
            and grant.expires_at > now
            and before(grant.created_at, grant.id, cursor)
        ]
        grants.sort(key=lambda grant: (grant.created_at, grant.id), reverse=True)
        return [(grant, self.world.clients[grant.client_id]) for grant in grants[: limit + 1]]

    async def live_grant_count(self, user_id: UUID, now: datetime) -> int:
        return sum(
            1
            for grant in self.world.grants.values()
            if grant.user_id == user_id and grant.revoked_at is None and grant.expires_at > now
        )

    async def live_client_grants(self, client_pk: UUID, *, lock: bool = False) -> list[McpGrant]:
        del lock
        grants = [g for g in self.world.grants.values() if g.client_id == client_pk and g.revoked_at is None]
        return sorted(grants, key=lambda grant: (grant.created_at, grant.id))

    async def add_grant(self, grant: McpGrant) -> None:
        self.world.grants[grant.id] = grant

    async def revoke_grant(self, grant_id: UUID, reason: str, now: datetime) -> bool:
        grant = self.world.grants.get(grant_id)
        revoked = grant is not None and grant.revoked_at is None
        if grant is not None and revoked:
            grant.revoked_at = now
            grant.revoke_reason = reason
        await self.revoke_grant_tokens(grant_id, now)
        return revoked

    async def revoke_client_grants(self, client_pk: UUID, reason: str, now: datetime) -> list[UUID]:
        targets = [g.id for g in self.world.grants.values() if g.client_id == client_pk and g.revoked_at is None]
        for grant_id in targets:
            await self.revoke_grant(grant_id, reason, now)
        return targets

    async def revoke_user_grants(self, user_id: UUID, reason: str, now: datetime) -> list[UUID]:
        targets = [g.id for g in self.world.grants.values() if g.user_id == user_id and g.revoked_at is None]
        for grant_id in targets:
            await self.revoke_grant(grant_id, reason, now)
        return targets

    async def revoke_grant_tokens(self, grant_id: UUID, now: datetime) -> None:
        for token in self.world.tokens.values():
            if token.grant_id == grant_id and token.revoked_at is None:
                token.revoked_at = now

    async def refresh_token(self, digest: bytes, *, lock: bool = False) -> McpRefreshToken | None:
        del lock
        return next((token for token in self.world.tokens.values() if token.token_hash == digest), None)

    async def add_refresh_token(self, token: McpRefreshToken) -> None:
        self.world.tokens[token.id] = token

    async def api_key_record(self, digest: bytes) -> ApiKeyRecord | None:
        key = next((key for key in self.world.keys.values() if key.key_hash == digest), None)
        if key is None:
            return None
        return ApiKeyRecord(key=key, user_status=self.world.users.get(key.user_id, "deleted"))

    async def owned_api_key(self, user_id: UUID, key_id: UUID, *, lock: bool = False) -> ApiKey | None:
        del lock
        key = self.world.keys.get(key_id)
        return key if key is not None and key.user_id == user_id else None

    async def api_key(self, key_id: UUID, *, lock: bool = False) -> ApiKey | None:
        del lock
        return self.world.keys.get(key_id)

    async def api_key_page(self, user_id: UUID, cursor: Cursor | None, limit: int) -> list[ApiKey]:
        keys = [
            key
            for key in self.world.keys.values()
            if key.user_id == user_id and key.revoked_at is None and before(key.created_at, key.id, cursor)
        ]
        keys.sort(key=lambda key: (key.created_at, key.id), reverse=True)
        return keys[: limit + 1]

    async def live_api_key_count(self, user_id: UUID, now: datetime) -> int:
        return sum(
            1
            for key in self.world.keys.values()
            if key.user_id == user_id and key.revoked_at is None and (key.expires_at is None or key.expires_at > now)
        )

    async def add_api_key(self, key: ApiKey) -> None:
        self.world.keys[key.id] = key

    async def revoke_api_key(self, key_id: UUID, now: datetime) -> bool:
        key = self.world.keys.get(key_id)
        if key is None or key.revoked_at is not None:
            return False
        key.revoked_at = now
        return True

    async def revoke_user_api_keys(self, user_id: UUID, now: datetime) -> list[bytes]:
        digests: list[bytes] = []
        for key in self.world.keys.values():
            if key.user_id == user_id and key.revoked_at is None:
                key.revoked_at = now
                digests.append(key.key_hash)
        return digests

    async def touch_grant(self, grant_id: UUID, now: datetime) -> None:
        self.world.grants[grant_id].last_used_at = now

    async def touch_client(self, client_pk: UUID, now: datetime) -> None:
        self.world.clients[client_pk].last_used_at = now

    async def touch_api_key(self, key_id: UUID, now: datetime) -> None:
        self.world.keys[key_id].last_used_at = now

    async def user_status(self, user_id: UUID) -> str | None:
        return self.world.users.get(user_id)

    async def spent_since(
        self,
        *,
        grant_id: UUID | None,
        api_key_id: UUID | None,
        since: datetime,
        exclude: tuple[str, UUID] | None,
    ) -> int:
        total = 0
        for reference, row in self.world.usage.items():
            owned = row.mcp_grant_id == grant_id if grant_id is not None else row.api_key_id == api_key_id
            if not owned or row.created_at <= since or reference == exclude:
                continue
            if row.status == UsageStatus.RESERVED.value:
                total += row.credits
            elif row.status == UsageStatus.COMMITTED.value:
                total += row.charged or 0
        return total

    async def reserve_usage(self, reservation: UsageReservation) -> None:
        reference = (reservation.reference_type, reservation.reference_id)
        existing = self.world.usage.get(reference)
        if existing is not None and existing.status == UsageStatus.COMMITTED.value:
            return
        self.world.usage[reference] = IntegrationUsage(
            id=new_id(),
            user_id=reservation.user_id,
            mcp_grant_id=reservation.grant_id,
            api_key_id=reservation.api_key_id,
            tool=reservation.tool,
            reference_type=reservation.reference_type,
            reference_id=reservation.reference_id,
            credits=reservation.credits,
            status=UsageStatus.RESERVED.value,
            charged=None,
            created_at=reservation.now,
            updated_at=reservation.now,
        )

    async def usage(self, reference_type: str, reference_id: UUID) -> IntegrationUsage | None:
        return self.world.usage.get((reference_type, reference_id))

    async def settle_usage(
        self, reference_type: str, reference_id: UUID, *, charged: int | None, released: bool
    ) -> bool:
        row = self.world.usage.get((reference_type, reference_id))
        if row is None or row.status != UsageStatus.RESERVED.value:
            return False
        if released:
            row.status = UsageStatus.RELEASED.value
        else:
            row.status = UsageStatus.COMMITTED.value
            row.charged = min(max(charged or 0, 0), row.credits)
        return True

    async def reduce_usage(self, reference_type: str, reference_id: UUID, *, by: int) -> None:
        row = self.world.usage.get((reference_type, reference_id))
        if row is not None and row.status == UsageStatus.COMMITTED.value:
            row.charged = max((row.charged or 0) - max(by, 0), 0)

    async def user_grants(self, user_id: UUID) -> list[tuple[McpGrant, McpClient]]:
        return [(g, self.world.clients[g.client_id]) for g in self.world.grants.values() if g.user_id == user_id]

    async def user_api_keys(self, user_id: UUID) -> list[ApiKey]:
        return [key for key in self.world.keys.values() if key.user_id == user_id]

    async def delete_user_data(self, user_id: UUID) -> None:
        self.world.grants = {k: g for k, g in self.world.grants.items() if g.user_id != user_id}
        self.world.keys = {k: key for k, key in self.world.keys.items() if key.user_id != user_id}

    async def purge(self, cutoffs: RetentionCutoffs) -> RetentionResult:
        del cutoffs
        return RetentionResult(refresh_tokens=0, grants=0, api_keys=0, dynamic_clients=0, usage=0)


@dataclass
class StaticLimits:
    value: IntegrationLimits = DEFAULT_LIMITS

    async def limits(self, session: AsyncSession) -> IntegrationLimits:
        del session
        return self.value


@dataclass
class ScriptedFetcher:
    documents: dict[str, FetchedDocument] = field(default_factory=dict[str, FetchedDocument])
    calls: list[str] = field(default_factory=list[str])

    async def fetch(self, url: str) -> FetchedDocument:
        self.calls.append(url)
        document = self.documents.get(url)
        if document is None:
            raise ClientDocumentError("the client metadata document could not be fetched")
        return document
