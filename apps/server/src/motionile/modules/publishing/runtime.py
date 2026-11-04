from collections.abc import Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.modules.access import resolve_access
from motionile.modules.platform import PlatformService, SettingValue
from motionile.modules.publishing.domain import Platform

REFRESH_LEAD_KEY = "publishing.token_refresh_lead_minutes"
MAX_ATTEMPTS_KEY = "publishing.max_attempts"
RETRY_BACKOFF_KEY = "publishing.retry_backoff_seconds"
RECONCILE_DELAY_KEY = "publishing.reconcile_delay_seconds"
SCHEDULER_ENABLED_KEY = "publishing.scheduler_enabled"
MAX_SCHEDULE_DAYS_KEY = "publishing.max_schedule_days"


def credits_key(platform: Platform) -> str:
    return f"publishing.credits.{platform.value}"


@dataclass(frozen=True, slots=True)
class PublishingLimits:
    max_attempts: int
    retry_backoff: timedelta
    reconcile_delay: timedelta
    max_schedule: timedelta
    scheduler_enabled: bool


class FlagGate(Protocol):
    async def is_enabled(self, session: AsyncSession, user_id: UUID, key: str) -> bool: ...


class PublishingRuntime(Protocol):
    async def refresh_lead(self, session: AsyncSession) -> timedelta: ...


class PublicationRuntime(Protocol):
    async def limits(self, session: AsyncSession) -> PublishingLimits: ...

    async def credits_for(self, session: AsyncSession, platforms: Iterable[Platform]) -> dict[Platform, int]: ...


def as_integer(key: str, value: SettingValue) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"setting {key} is not an integer")
    return value


def credits_value(platform: Platform, raw: SettingValue) -> int:
    return max(as_integer(credits_key(platform), raw), 0)


def as_boolean(key: str, value: SettingValue) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"setting {key} is not a boolean")
    return value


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
        return timedelta(minutes=as_integer(REFRESH_LEAD_KEY, value))

    async def limits(self, session: AsyncSession) -> PublishingLimits:
        settings = PlatformService(session, self._redis)
        return PublishingLimits(
            max_attempts=as_integer(MAX_ATTEMPTS_KEY, await settings.setting_value(MAX_ATTEMPTS_KEY)),
            retry_backoff=timedelta(
                seconds=as_integer(RETRY_BACKOFF_KEY, await settings.setting_value(RETRY_BACKOFF_KEY))
            ),
            reconcile_delay=timedelta(
                seconds=as_integer(RECONCILE_DELAY_KEY, await settings.setting_value(RECONCILE_DELAY_KEY))
            ),
            max_schedule=timedelta(
                days=as_integer(MAX_SCHEDULE_DAYS_KEY, await settings.setting_value(MAX_SCHEDULE_DAYS_KEY))
            ),
            scheduler_enabled=as_boolean(SCHEDULER_ENABLED_KEY, await settings.setting_value(SCHEDULER_ENABLED_KEY)),
        )

    async def credits_for(self, session: AsyncSession, platforms: Iterable[Platform]) -> dict[Platform, int]:
        settings = PlatformService(session, self._redis)
        return {
            platform: credits_value(platform, await settings.setting_value(credits_key(platform)))
            for platform in set(platforms)
        }
