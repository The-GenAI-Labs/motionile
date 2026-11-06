from dataclasses import dataclass
from typing import Final, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.modules.platform import PlatformService

MAX_PROFILES_KEY: Final = "brand.max_profiles_per_user"
MAX_PRONUNCIATIONS_KEY: Final = "brand.max_pronunciations"
MAX_BANNED_WORDS_KEY: Final = "brand.max_banned_words"
LOGO_MAX_BYTES_KEY: Final = "brand.logo_max_bytes"


@dataclass(frozen=True, slots=True)
class BrandLimits:
    max_profiles_per_user: int
    max_pronunciations: int
    max_banned_words: int
    logo_max_bytes: int


class BrandRuntime(Protocol):
    async def limits(self, session: AsyncSession) -> BrandLimits: ...


class PlatformBrandRuntime:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def limits(self, session: AsyncSession) -> BrandLimits:
        platform = PlatformService(session, self._redis)
        return BrandLimits(
            max_profiles_per_user=await self._integer(platform, MAX_PROFILES_KEY),
            max_pronunciations=await self._integer(platform, MAX_PRONUNCIATIONS_KEY),
            max_banned_words=await self._integer(platform, MAX_BANNED_WORDS_KEY),
            logo_max_bytes=await self._integer(platform, LOGO_MAX_BYTES_KEY),
        )

    @staticmethod
    async def _integer(platform: PlatformService, key: str) -> int:
        value = await platform.setting_value(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"setting {key} is not an integer")
        return value
