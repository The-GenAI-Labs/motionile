import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.core.security.reauthentication import RecentAuthentications
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.integrations.api_keys import api_key_digest, generate_api_key, is_api_key
from motionile.modules.integrations.cache import CachedPrincipal
from motionile.modules.integrations.deps import IntegrationsDeps
from motionile.modules.integrations.domain import (
    MAX_API_KEY_LIFETIME,
    REFERENCE_TYPES,
    SPEND_WINDOW,
    IntegrationPrincipal,
    RevokeReason,
)
from motionile.modules.integrations.exceptions import (
    ApiKeyExpiryInvalidError,
    ApiKeyLimitReachedError,
    ApiKeyNotFoundError,
    DailyCreditLimitTooHighError,
    DailyLimitExceededError,
    GrantNotFoundError,
    InvalidTokenError,
)
from motionile.modules.integrations.models import ApiKey
from motionile.modules.integrations.ports import IntegrationsStore, UsageReservation
from motionile.modules.integrations.revocation import revoke_grant
from motionile.modules.integrations.schemas import (
    ApiKeyCreatedView,
    ApiKeyCreateRequest,
    ApiKeyView,
    GrantUpdateRequest,
    GrantView,
)
from motionile.modules.integrations.scopes import canonical_scopes, client_ceiling
from motionile.modules.integrations.tokens import MAX_TOKEN_LENGTH
from motionile.modules.integrations.views import api_key_view, grant_view

TOOL_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
ACTIVE_USER: Final = "active"

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Page[ItemT]:
    items: list[ItemT] = field(default_factory=list[ItemT])
    next_cursor: Cursor | None = None


class IntegrationsService:
    def __init__(self, deps: IntegrationsDeps) -> None:
        self.deps = deps

    def store(self, session: AsyncSession) -> IntegrationsStore:
        return self.deps.store_factory(session)

    async def authenticate_bearer(self, token: str) -> IntegrationPrincipal:
        if not token or len(token) > MAX_TOKEN_LENGTH:
            raise InvalidTokenError
        if is_api_key(token):
            return await self.api_key_principal(token)
        return await self.access_token_principal(token)

    async def access_token_principal(self, token: str) -> IntegrationPrincipal:
        claims = self.deps.tokens.decode(token)
        cache = self.deps.cache
        if await cache.token_denied(claims.token_id) or await cache.grant_denied(claims.grant_id):
            raise InvalidTokenError
        now = self.deps.clock.now()
        cached = await cache.grant(claims.grant_id)
        if cached is None:
            cached = await self.load_grant(claims.grant_id, now)
            await cache.remember_grant(claims.grant_id, cached)
        if (
            cached.expires_at is None
            or cached.expires_at <= now
            or cached.user_id != claims.user_id
            or cached.client_id != claims.client_id
        ):
            raise InvalidTokenError
        base = cached.principal()
        scopes = base.scopes & claims.scopes
        if not scopes:
            raise InvalidTokenError
        if await cache.should_touch("grant", claims.grant_id):
            async with self.deps.transaction() as session:
                await self.store(session).touch_grant(claims.grant_id, now)
        return replace(base, scopes=frozenset(scopes))

    async def load_grant(self, grant_id: UUID, now: datetime) -> CachedPrincipal:
        async with self.deps.transaction() as session:
            record = await self.store(session).grant_record(grant_id)
        if (
            record is None
            or record.grant.revoked_at is not None
            or record.grant.expires_at <= now
            or record.client.blocked_at is not None
            or record.user_status != ACTIVE_USER
        ):
            raise InvalidTokenError
        scopes = frozenset(record.grant.scopes) & client_ceiling(record.client)
        if not scopes:
            raise InvalidTokenError
        principal = IntegrationPrincipal(
            user_id=record.grant.user_id,
            scopes=scopes,
            grant_id=record.grant.id,
            api_key_id=None,
            client_id=record.client.client_id,
            client_name=record.client.name,
            daily_credit_limit=record.grant.daily_credit_limit,
        )
        return CachedPrincipal.of(principal, record.grant.expires_at)

    async def api_key_principal(self, token: str) -> IntegrationPrincipal:
        digest = api_key_digest(token)
        cache = self.deps.cache
        if digest is None or await cache.api_key_denied(digest):
            raise InvalidTokenError
        now = self.deps.clock.now()
        cached = await cache.api_key(digest)
        if cached is None:
            cached = await self.load_api_key(digest, now)
            await cache.remember_api_key(digest, cached)
        if cached.expires_at is not None and cached.expires_at <= now:
            raise InvalidTokenError
        principal = cached.principal()
        if principal.api_key_id is not None and await cache.should_touch("api_key", principal.api_key_id):
            async with self.deps.transaction() as session:
                await self.store(session).touch_api_key(principal.api_key_id, now)
        return principal

    async def load_api_key(self, digest: bytes, now: datetime) -> CachedPrincipal:
        async with self.deps.transaction() as session:
            record = await self.store(session).api_key_record(digest)
            if (
                record is None
                or record.key.revoked_at is not None
                or (record.key.expires_at is not None and record.key.expires_at <= now)
                or record.user_status != ACTIVE_USER
            ):
                raise InvalidTokenError
            limit = record.key.daily_credit_limit
            if limit is None:
                limit = (await self.deps.limits.limits(session)).clamped_default()
        principal = IntegrationPrincipal(
            user_id=record.key.user_id,
            scopes=frozenset(record.key.scopes),
            grant_id=None,
            api_key_id=record.key.id,
            client_id=None,
            client_name=record.key.name,
            daily_credit_limit=limit,
        )
        return CachedPrincipal.of(principal, record.key.expires_at)

    async def daily_limit(self, session: AsyncSession, principal: IntegrationPrincipal, *, lock: bool) -> int | None:
        store = self.store(session)
        if principal.grant_id is not None:
            grant = await store.grant(principal.grant_id, lock=lock)
            if grant is None or grant.revoked_at is not None or grant.user_id != principal.user_id:
                raise InvalidTokenError
            return grant.daily_credit_limit
        if principal.api_key_id is not None:
            key = await store.api_key(principal.api_key_id, lock=lock)
            if key is None or key.revoked_at is not None or key.user_id != principal.user_id:
                raise InvalidTokenError
            if key.daily_credit_limit is not None:
                return key.daily_credit_limit
            return (await self.deps.limits.limits(session)).clamped_default()
        return None

    async def spent(
        self, session: AsyncSession, principal: IntegrationPrincipal, exclude: tuple[str, UUID] | None
    ) -> int:
        return await self.store(session).spent_since(
            grant_id=principal.grant_id,
            api_key_id=principal.api_key_id,
            since=self.deps.clock.now() - SPEND_WINDOW,
            exclude=exclude,
        )

    async def remaining_daily_credits(self, principal: IntegrationPrincipal) -> int | None:
        async with self.deps.transaction() as session:
            limit = await self.daily_limit(session, principal, lock=False)
            if limit is None:
                return None
            return max(0, limit - await self.spent(session, principal, None))

    async def reserve_spend(  # noqa: PLR0913
        self,
        session: AsyncSession,
        principal: IntegrationPrincipal,
        *,
        tool: str,
        reference_type: str,
        reference_id: UUID,
        credits: int,  # noqa: A002
    ) -> None:
        if TOOL_PATTERN.fullmatch(tool) is None or reference_type not in REFERENCE_TYPES or credits < 0:
            raise ValueError("invalid spend reservation")
        limit = await self.daily_limit(session, principal, lock=True)
        if limit is None:
            return
        remaining = max(0, limit - await self.spent(session, principal, (reference_type, reference_id)))
        if credits > remaining:
            raise DailyLimitExceededError(remaining)
        await self.store(session).reserve_usage(
            UsageReservation(
                user_id=principal.user_id,
                grant_id=principal.grant_id,
                api_key_id=principal.api_key_id if principal.grant_id is None else None,
                tool=tool,
                reference_type=reference_type,
                reference_id=reference_id,
                credits=credits,
                now=self.deps.clock.now(),
            )
        )

    async def settle_spend(
        self,
        session: AsyncSession,
        *,
        reference_type: str,
        reference_id: UUID,
        charged: int | None,
        released: bool,
    ) -> None:
        await self.store(session).settle_usage(reference_type, reference_id, charged=charged, released=released)

    async def audit(
        self, session: AsyncSession, action: str, user_id: UUID, target: tuple[str, UUID], context: AuditContext | None
    ) -> None:
        await self.deps.audit(
            session,
            AuditEvent(
                action=action,
                actor_type=ActorType.USER,
                actor_user_id=user_id,
                target_type=target[0],
                target_id=str(target[1]),
            ),
            context,
        )

    async def grants(self, user_id: UUID, cursor: Cursor | None, limit: int) -> Page[GrantView]:
        async with self.deps.transaction() as session:
            rows = await self.store(session).grant_page(user_id, self.deps.clock.now(), cursor, limit)
        items = [grant_view(grant, client) for grant, client in rows[:limit]]
        if len(rows) <= limit:
            return Page(items=items)
        last = rows[limit - 1][0]
        return Page(items=items, next_cursor=Cursor(last.created_at, last.id))

    async def update_grant(
        self, user_id: UUID, grant_id: UUID, body: GrantUpdateRequest, context: AuditContext | None = None
    ) -> GrantView:
        async with self.deps.transaction() as session:
            store = self.store(session)
            grant = await store.owned_grant(user_id, grant_id, lock=True)
            if grant is None or grant.revoked_at is not None:
                raise GrantNotFoundError
            maximum = (await self.deps.limits.limits(session)).max_daily_credit_limit
            if body.daily_credit_limit > maximum:
                raise DailyCreditLimitTooHighError(extensions={"maximum": maximum})
            grant.daily_credit_limit = body.daily_credit_limit
            grant.updated_at = self.deps.clock.now()
            client = await store.client(grant.client_id)
            if client is None:
                raise GrantNotFoundError
            await self.deps.cache.forget_grant(grant.id)
            await self.audit(session, "integrations.grant.updated", user_id, ("mcp_grant", grant.id), context)
            return grant_view(grant, client)

    async def revoke_grant(self, user_id: UUID, grant_id: UUID, context: AuditContext | None = None) -> None:
        async with self.deps.transaction() as session:
            store = self.store(session)
            grant = await store.owned_grant(user_id, grant_id, lock=True)
            if grant is None or grant.revoked_at is not None:
                raise GrantNotFoundError
            await revoke_grant(self.deps.cache, store, grant.id, RevokeReason.USER.value, self.deps.clock.now())
            await self.audit(session, "integrations.grant.revoked", user_id, ("mcp_grant", grant.id), context)

    async def api_keys(self, user_id: UUID, cursor: Cursor | None, limit: int) -> Page[ApiKeyView]:
        now = self.deps.clock.now()
        async with self.deps.transaction() as session:
            rows = await self.store(session).api_key_page(user_id, cursor, limit)
        items = [api_key_view(key, now) for key in rows[:limit]]
        if len(rows) <= limit:
            return Page(items=items)
        last = rows[limit - 1]
        return Page(items=items, next_cursor=Cursor(last.created_at, last.id))

    async def create_api_key(
        self,
        user_id: UUID,
        body: ApiKeyCreateRequest,
        context: AuditContext | None = None,
        *,
        family_id: UUID | None,
    ) -> ApiKeyCreatedView:
        await RecentAuthentications(self.deps.redis, self.deps.clock).require_family(family_id)
        now = self.deps.clock.now()
        if body.expires_at is not None and not now < body.expires_at <= now + MAX_API_KEY_LIFETIME:
            raise ApiKeyExpiryInvalidError
        async with self.deps.transaction() as session:
            store = self.store(session)
            limits = await self.deps.limits.limits(session)
            if body.daily_credit_limit is not None and body.daily_credit_limit > limits.max_daily_credit_limit:
                raise DailyCreditLimitTooHighError(extensions={"maximum": limits.max_daily_credit_limit})
            if await store.user_status(user_id) != ACTIVE_USER:
                raise InvalidTokenError
            if await store.live_api_key_count(user_id, now) >= limits.max_api_keys_per_user:
                raise ApiKeyLimitReachedError(extensions={"maximum": limits.max_api_keys_per_user})
            generated = generate_api_key()
            key = ApiKey(
                id=new_id(),
                user_id=user_id,
                name=body.name,
                prefix=generated.prefix,
                key_hash=generated.digest,
                scopes=list(canonical_scopes(body.scopes)),
                daily_credit_limit=body.daily_credit_limit,
                expires_at=body.expires_at,
                created_at=now,
                updated_at=now,
            )
            await store.add_api_key(key)
            await self.audit(session, "integrations.api_key.created", user_id, ("api_key", key.id), context)
            view = api_key_view(key, now)
        return ApiKeyCreatedView(api_key=view, key=generated.key)

    async def revoke_api_key(self, user_id: UUID, key_id: UUID, context: AuditContext | None = None) -> None:
        async with self.deps.transaction() as session:
            store = self.store(session)
            key = await store.owned_api_key(user_id, key_id, lock=True)
            if key is None or key.revoked_at is not None:
                raise ApiKeyNotFoundError
            await self.deps.cache.deny_api_key(key.key_hash)
            await store.revoke_api_key(key.id, self.deps.clock.now())
            await self.audit(session, "integrations.api_key.revoked", user_id, ("api_key", key.id), context)
