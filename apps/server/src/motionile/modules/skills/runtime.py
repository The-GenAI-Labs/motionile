from typing import Final, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.modules.platform import PlatformService

MAX_PER_USER_KEY: Final = "skills.max_per_user"
PREVIEW_CREDITS_KEY: Final = "skills.preview_credits"
MAX_VERSIONS_PER_SKILL_KEY: Final = "skills.max_versions_per_skill"
MAX_BYTES_PER_USER_KEY: Final = "skills.max_bytes_per_user"


class SkillSettings(Protocol):
    async def max_per_user(self, session: AsyncSession) -> int: ...

    async def max_versions_per_skill(self, session: AsyncSession) -> int: ...

    async def max_bytes_per_user(self, session: AsyncSession) -> int: ...


class PlatformSkillSettings:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def _integer(self, session: AsyncSession, key: str) -> int:
        value = await PlatformService(session, self._redis).setting_value(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"setting {key} is not an integer")
        return value

    async def max_per_user(self, session: AsyncSession) -> int:
        return await self._integer(session, MAX_PER_USER_KEY)

    async def max_versions_per_skill(self, session: AsyncSession) -> int:
        return await self._integer(session, MAX_VERSIONS_PER_SKILL_KEY)

    async def max_bytes_per_user(self, session: AsyncSession) -> int:
        return await self._integer(session, MAX_BYTES_PER_USER_KEY)
