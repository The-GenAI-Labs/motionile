from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError

from motionile.core.redis import RedisStore
from motionile.modules.integrations.domain import LAST_USED_THROTTLE, PRINCIPAL_CACHE_TTL, IntegrationPrincipal

GRANT_NAMESPACE: Final = "integrations.grant"
GRANT_DENIED_NAMESPACE: Final = "integrations.grant_denied"
JTI_DENIED_NAMESPACE: Final = "integrations.jti_denied"
API_KEY_NAMESPACE: Final = "integrations.api_key"
API_KEY_DENIED_NAMESPACE: Final = "integrations.api_key_denied"
TOUCH_NAMESPACE: Final = "integrations.touch"
API_KEY_DENY_TTL: Final = PRINCIPAL_CACHE_TTL * 2


class CachedPrincipal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: UUID
    scopes: list[str]
    grant_id: UUID | None
    api_key_id: UUID | None
    client_id: str | None
    client_name: str | None
    daily_credit_limit: int | None
    expires_at: datetime | None

    @classmethod
    def of(cls, principal: IntegrationPrincipal, expires_at: datetime | None) -> "CachedPrincipal":
        return cls(
            user_id=principal.user_id,
            scopes=sorted(principal.scopes),
            grant_id=principal.grant_id,
            api_key_id=principal.api_key_id,
            client_id=principal.client_id,
            client_name=principal.client_name,
            daily_credit_limit=principal.daily_credit_limit,
            expires_at=expires_at,
        )

    def principal(self) -> IntegrationPrincipal:
        return IntegrationPrincipal(
            user_id=self.user_id,
            scopes=frozenset(self.scopes),
            grant_id=self.grant_id,
            api_key_id=self.api_key_id,
            client_id=self.client_id,
            client_name=self.client_name,
            daily_credit_limit=self.daily_credit_limit,
        )


class PrincipalCache:
    def __init__(self, redis: RedisStore, grant_deny_ttl: timedelta) -> None:
        self.redis = redis
        self.grant_deny_ttl = grant_deny_ttl

    def key(self, namespace: str, part: str) -> str:
        return self.redis.keys.key(namespace, part)

    async def read(self, namespace: str, part: str) -> CachedPrincipal | None:
        raw = await self.redis.get(self.key(namespace, part))
        if raw is None:
            return None
        try:
            return CachedPrincipal.model_validate_json(raw)
        except ValidationError:
            await self.redis.delete(self.key(namespace, part))
            return None

    async def write(self, namespace: str, part: str, cached: CachedPrincipal) -> None:
        await self.redis.set(self.key(namespace, part), cached.model_dump_json(), ttl=PRINCIPAL_CACHE_TTL)

    async def grant(self, grant_id: UUID) -> CachedPrincipal | None:
        return await self.read(GRANT_NAMESPACE, str(grant_id))

    async def remember_grant(self, grant_id: UUID, cached: CachedPrincipal) -> None:
        await self.write(GRANT_NAMESPACE, str(grant_id), cached)

    async def forget_grant(self, grant_id: UUID) -> None:
        await self.redis.delete(self.key(GRANT_NAMESPACE, str(grant_id)))

    async def deny_grant(self, grant_id: UUID) -> None:
        await self.redis.set(self.key(GRANT_DENIED_NAMESPACE, str(grant_id)), "1", ttl=self.grant_deny_ttl)
        await self.forget_grant(grant_id)

    async def grant_denied(self, grant_id: UUID) -> bool:
        return await self.redis.get(self.key(GRANT_DENIED_NAMESPACE, str(grant_id))) is not None

    async def deny_token(self, token_id: UUID, ttl: timedelta) -> None:
        if ttl > timedelta(0):
            await self.redis.set(self.key(JTI_DENIED_NAMESPACE, str(token_id)), "1", ttl=ttl)

    async def token_denied(self, token_id: UUID) -> bool:
        return await self.redis.get(self.key(JTI_DENIED_NAMESPACE, str(token_id))) is not None

    async def api_key(self, digest: bytes) -> CachedPrincipal | None:
        return await self.read(API_KEY_NAMESPACE, digest.hex())

    async def remember_api_key(self, digest: bytes, cached: CachedPrincipal) -> None:
        await self.write(API_KEY_NAMESPACE, digest.hex(), cached)

    async def deny_api_key(self, digest: bytes) -> None:
        await self.redis.set(self.key(API_KEY_DENIED_NAMESPACE, digest.hex()), "1", ttl=API_KEY_DENY_TTL)
        await self.redis.delete(self.key(API_KEY_NAMESPACE, digest.hex()))

    async def api_key_denied(self, digest: bytes) -> bool:
        return await self.redis.get(self.key(API_KEY_DENIED_NAMESPACE, digest.hex())) is not None

    async def should_touch(self, kind: str, identifier: UUID) -> bool:
        return await self.redis.set_if_absent(
            self.redis.keys.key(TOUCH_NAMESPACE, kind, identifier), "1", ttl=LAST_USED_THROTTLE
        )
