from datetime import timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.modules.access import resolve_access
from motionile.modules.platform import PlatformService

REFRESH_LEAD_KEY = "publishing.token_refresh_lead_minutes"


class FlagGate(Protocol):
    async def is_enabled(self, session: AsyncSession, user_id: UUID, key: str) -> bool: ...


class PublishingRuntime(Protocol):
    async def refresh_lead(self, session: AsyncSession) -> timedelta: ...


class PlatformFlagGate:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def is_enabled(self, session: AsyncSession, user_id: UUID, key: str) -> bool:
        platform = PlatformService(session, self._redis)
        flag = await platform.repository.flag(key)
        if flag is None:
            return False
        access = await resolve_access(session, self._redis, user_id)
        return platform.evaluate_flag(flag, user_id, access.roles)


class PlatformPublishingRuntime:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def refresh_lead(self, session: AsyncSession) -> timedelta:
        value = await PlatformService(session, self._redis).setting_value(REFRESH_LEAD_KEY)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"setting {REFRESH_LEAD_KEY} is not an integer")
        return timedelta(minutes=value)
