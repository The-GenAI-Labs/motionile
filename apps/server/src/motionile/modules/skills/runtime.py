from typing import Final, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.modules.platform import PlatformService

MAX_PER_USER_KEY: Final = "skills.max_per_user"
PREVIEW_CREDITS_KEY: Final = "skills.preview_credits"


class SkillSettings(Protocol):
    async def max_per_user(self, session: AsyncSession) -> int: ...


class PlatformSkillSettings:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def max_per_user(self, session: AsyncSession) -> int:
        value = await PlatformService(session, self._redis).setting_value(MAX_PER_USER_KEY)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"setting {MAX_PER_USER_KEY} is not an integer")
        return value
