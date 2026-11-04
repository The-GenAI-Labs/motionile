from datetime import timedelta
from typing import Final, cast
from uuid import UUID

from motionile.core.db import Database
from motionile.core.idempotency import (
    IdempotencyKeyReusedError,
    IdempotencyRepository,
    IdempotencyScope,
    IdempotencyService,
    Replay,
    StoredResponse,
)
from motionile.core.metrics import emit_mcp_request
from motionile.core.ratelimit.limiter import RateLimiter, RateLimitIdentity
from motionile.core.redis import RedisStore
from motionile.mcp.ports import ReplayClaim, StoredResult
from motionile.mcp.principal import McpPrincipal
from motionile.modules.audit import ActorType, AuditEvent, record

KEY_NAMESPACE: Final = "mcp.confirmation"
CLAIM_VALUE: Final = b"1"


class RateLimitThrottle:
    def __init__(self, limiter: RateLimiter) -> None:
        self._limiter = limiter

    async def retry_after(self, policy: str, principal: McpPrincipal) -> int | None:
        decision = await self._limiter.check(
            self._limiter.policy(policy),
            RateLimitIdentity(user_id=str(principal.user_id), principal_id=principal.key),
        )
        if decision is None or decision.allowed:
            return None
        return max(decision.reset_seconds, 1)


class DatabaseAudit:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def record(
        self, principal: McpPrincipal, action: str, target: tuple[str, str] | None, metadata: dict[str, str | int]
    ) -> None:
        details: dict[str, str | int] = {**metadata, "principal": principal.kind}
        if principal.client_id is not None:
            details["clientId"] = principal.client_id[:200]
        if principal.grant_id is not None:
            details["grantId"] = str(principal.grant_id)
        if principal.api_key_id is not None:
            details["apiKeyId"] = str(principal.api_key_id)
        event = AuditEvent(
            action=action,
            actor_type=ActorType.API_KEY if principal.api_key_id is not None else ActorType.MCP_CLIENT,
            actor_user_id=principal.user_id,
            target_type=target[0] if target is not None else None,
            target_id=target[1] if target is not None else None,
            metadata=details,
        )
        async with self._database.transaction() as session:
            await record(session, event)


class EmfMetrics:
    def tool_call(self, tool: str, outcome: str) -> None:
        emit_mcp_request(tool, outcome)


class RedisKeyValue:
    def __init__(self, store: RedisStore) -> None:
        self._store = store

    def _key(self, name: str) -> str:
        return self._store.keys.key(KEY_NAMESPACE, name)

    async def put(self, key: str, value: bytes, ttl: timedelta) -> None:
        await self._store.set(self._key(key), value, ttl=ttl)

    async def get(self, key: str) -> bytes | None:
        return await self._store.get(self._key(key))

    async def take(self, key: str) -> bytes | None:
        return await self._store.take(self._key(key))

    async def claim(self, key: str, ttl: timedelta) -> bool:
        return await self._store.set_if_absent(self._key(key), CLAIM_VALUE, ttl=ttl)


def stored_body(body: object) -> dict[str, object]:
    if not isinstance(body, dict):
        return {}
    return dict(cast("dict[str, object]", body))


class IdempotencyReplays:
    def __init__(self, service: IdempotencyService) -> None:
        self._service = service

    async def lookup(self, user_id: UUID, scope: str, key: str, fingerprint: bytes) -> StoredResult | None:
        async with self._service.database.transaction() as session:
            existing = await IdempotencyRepository(session).find(IdempotencyScope(scope, user_id, key))
        if existing is None:
            return None
        if existing.request_hash != fingerprint:
            raise IdempotencyKeyReusedError("This idempotencyKey was already used with different arguments.")
        if existing.status != "completed":
            return None
        return StoredResult(stored_body(existing.response_body))

    async def claim(self, user_id: UUID, scope: str, key: str, fingerprint: bytes) -> ReplayClaim | StoredResult:
        outcome = await self._service.begin(IdempotencyScope(scope, user_id, key), fingerprint)
        if isinstance(outcome, Replay):
            return StoredResult(stored_body(outcome.response.body))
        return ReplayClaim(outcome.record_id)

    async def complete(self, claim: ReplayClaim, body: dict[str, object]) -> None:
        await self._service.complete(claim.record_id, StoredResponse(200, body, {}))

    async def release(self, claim: ReplayClaim) -> None:
        await self._service.release(claim.record_id)
