from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.modules.integrations.domain import IntegrationLimits
from motionile.modules.platform import PlatformService

DEFAULT_DAILY_LIMIT_KEY: Final = "integrations.default_daily_credit_limit"
MAX_DAILY_LIMIT_KEY: Final = "integrations.max_daily_credit_limit"
MAX_API_KEYS_KEY: Final = "integrations.max_api_keys_per_user"
MAX_CLIENTS_KEY: Final = "integrations.max_clients_per_user"


class PlatformLimitsReader:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def limits(self, session: AsyncSession) -> IntegrationLimits:
        platform = PlatformService(session, self._redis)
        return IntegrationLimits(
            default_daily_credit_limit=await self._integer(platform, DEFAULT_DAILY_LIMIT_KEY),
            max_daily_credit_limit=await self._integer(platform, MAX_DAILY_LIMIT_KEY),
            max_api_keys_per_user=await self._integer(platform, MAX_API_KEYS_KEY),
            max_clients_per_user=await self._integer(platform, MAX_CLIENTS_KEY),
        )

    @staticmethod
    async def _integer(platform: PlatformService, key: str) -> int:
        value = await platform.setting_value(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"setting {key} is not an integer")
        return value
