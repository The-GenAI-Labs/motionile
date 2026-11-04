from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.modules.generation import RuntimeSettings, estimate_credits
from motionile.modules.platform import PlatformService, SettingValue

MILLISECONDS_PER_SECOND = 1_000
FALLBACK_SECONDS = 30


class PlatformSettingsReader:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def value(self, session: AsyncSession, key: str) -> SettingValue:
        return await PlatformService(session, self._redis).setting_value(key)


class GenerationRenderPricing:
    def __init__(self, settings: RuntimeSettings) -> None:
        self._settings = settings

    async def extra_aspect_credits(self, session: AsyncSession, duration_ms: int | None) -> int:
        parameters = await self._settings.charging(session)
        seconds = -(-duration_ms // MILLISECONDS_PER_SECOND) if duration_ms else FALLBACK_SECONDS
        single = estimate_credits(parameters, seconds, 1, cloned_voice=False)
        double = estimate_credits(parameters, seconds, 2, cloned_voice=False)
        return double - single
