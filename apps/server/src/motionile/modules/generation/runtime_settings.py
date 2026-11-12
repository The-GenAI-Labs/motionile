from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.engine.ai.storyboard import StoryboardLimits
from motionile.modules.generation.charging import ChargingParameters, CustomChargingParameters
from motionile.modules.generation.library_policy import LibraryPolicy, RenderCaps, library_policy
from motionile.modules.generation.ports import SettingsReader
from motionile.modules.platform import PlatformService, SettingValue

MILLI = 1_000
JOB_RESERVATION_TTL = timedelta(days=120)


@dataclass(frozen=True, slots=True)
class MediaLimitsSettings:
    enabled: bool
    generation_enabled: bool
    max_requests_per_job: int
    max_generated_images_per_job: int


class PlatformSettingsReader:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def value(self, session: AsyncSession, key: str) -> SettingValue:
        return await PlatformService(session, self._redis).setting_value(key)


def as_integer(key: str, value: SettingValue) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"setting {key} is not an integer")
    return value


def as_strings(key: str, value: SettingValue) -> list[str]:
    if not isinstance(value, list):
        raise TypeError(f"setting {key} is not a list")
    return value


class RuntimeSettings:
    def __init__(self, reader: SettingsReader) -> None:
        self._reader = reader

    async def integer(self, session: AsyncSession, key: str) -> int:
        return as_integer(key, await self._reader.value(session, key))

    async def charging(self, session: AsyncSession) -> ChargingParameters:
        return ChargingParameters(
            base_credits=await self.integer(session, "charging.base_credits"),
            credits_per_second=await self.integer(session, "charging.credits_per_second"),
            extra_aspect_percent=await self.integer(session, "charging.extra_aspect_percent"),
            cloned_voice_premium=await self.integer(session, "charging.cloned_voice_premium"),
            web_search_credits=await self.integer(session, "charging.web_search_credits"),
            preview_credits=await self.integer(session, "skills.preview_credits"),
            generated_image_credits=await self.integer(session, "charging.generated_image_credits"),
            library_weight_percent=await self.integer(session, "charging.library_weight_percent"),
        )

    async def media_limits(self, session: AsyncSession) -> MediaLimitsSettings:
        return MediaLimitsSettings(
            enabled=await self.boolean(session, "media.enabled"),
            generation_enabled=await self.boolean(session, "media.generation_enabled"),
            max_requests_per_job=await self.integer(session, "media.max_requests_per_job"),
            max_generated_images_per_job=await self.integer(session, "media.max_generated_images_per_job"),
        )

    async def library_policy(self, session: AsyncSession, caps: RenderCaps) -> LibraryPolicy:
        return await library_policy(self._reader, session, caps)

    async def review_hold_hours(self, session: AsyncSession) -> int:
        return await self.integer(session, "safety.review_hold_hours")

    async def custom_charging(self, session: AsyncSession) -> CustomChargingParameters:
        return CustomChargingParameters(
            base_credits=await self.integer(session, "charging.custom_base_credits"),
            credits_per_second=await self.integer(session, "charging.custom_credits_per_second"),
            repair_percent=await self.integer(session, "charging.custom_repair_percent"),
        )

    async def boolean(self, session: AsyncSession, key: str) -> bool:
        value = await self._reader.value(session, key)
        if not isinstance(value, bool):
            raise TypeError(f"setting {key} is not a boolean")
        return value

    async def skill_token_budget(self, session: AsyncSession) -> int:
        return await self.integer(session, "ai.skill_token_budget")

    async def strings(self, session: AsyncSession, key: str) -> list[str]:
        return as_strings(key, await self._reader.value(session, key))

    async def max_active_jobs(self, session: AsyncSession) -> int:
        return await self.integer(session, "jobs.max_active_per_user")

    async def languages(self, session: AsyncSession) -> list[str]:
        return as_strings("preferences.languages", await self._reader.value(session, "preferences.languages"))

    async def aspects(self, session: AsyncSession) -> list[str]:
        return as_strings("preferences.aspects", await self._reader.value(session, "preferences.aspects"))

    async def approval_timeout(self, session: AsyncSession) -> timedelta:
        return timedelta(hours=await self.integer(session, "ai.approval_timeout_hours"))

    async def stage_timeout(self, session: AsyncSession) -> timedelta:
        return timedelta(minutes=await self.integer(session, "ai.stage_timeout_minutes"))

    async def storyboard_limits(self, session: AsyncSession) -> StoryboardLimits:
        minimum = await self.integer(session, "ai.speaking_rate_min_milli_wps")
        maximum = await self.integer(session, "ai.speaking_rate_max_milli_wps")
        return StoryboardLimits(min_words_per_second=minimum / MILLI, max_words_per_second=maximum / MILLI)
