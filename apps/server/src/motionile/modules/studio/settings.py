from dataclasses import dataclass
from typing import Final, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.modules.platform import PlatformService, SettingValue
from motionile.modules.studio.domain import ExportResolution

MILLI: Final = 1000


@dataclass(frozen=True, slots=True)
class StudioLimits:
    enabled: bool
    agent_enabled: bool
    max_projects_per_user: int
    max_assets_per_project: int
    upload_max_bytes: int
    upload_max_seconds: int
    transcript_max_seconds: int
    agent_max_steps: int
    agent_token_budget: int
    max_assets_per_user_per_day: int
    transcript_daily_seconds_per_user: int
    transcript_cost_micros_per_minute: int


@dataclass(frozen=True, slots=True)
class StudioCharging:
    agent_turn_credits: int
    export_base_credits: int
    export_millicredits_per_second_720p: int
    export_millicredits_per_second_1080p: int

    def export_credits(self, duration_ms: int, resolution: ExportResolution) -> int:
        rate = (
            self.export_millicredits_per_second_1080p
            if resolution is ExportResolution.FULL_HD
            else self.export_millicredits_per_second_720p
        )
        return self.export_base_credits + ceil_div(duration_ms * rate, MILLI * MILLI)


def ceil_div(numerator: int, denominator: int) -> int:
    return -(-numerator // denominator)


class StudioSettings(Protocol):
    async def limits(self, session: AsyncSession) -> StudioLimits: ...

    async def charging(self, session: AsyncSession) -> StudioCharging: ...


def integer_of(key: str, value: SettingValue) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"setting {key} is not an integer")
    return value


def boolean_of(key: str, value: SettingValue) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"setting {key} is not a boolean")
    return value


class PlatformStudioSettings:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def limits(self, session: AsyncSession) -> StudioLimits:
        platform = PlatformService(session, self._redis)

        async def integer(key: str) -> int:
            return integer_of(key, await platform.setting_value(key))

        async def boolean(key: str) -> bool:
            return boolean_of(key, await platform.setting_value(key))

        return StudioLimits(
            enabled=await boolean("studio.enabled"),
            agent_enabled=await boolean("studio.agent_enabled"),
            max_projects_per_user=await integer("studio.max_projects_per_user"),
            max_assets_per_project=await integer("studio.max_assets_per_project"),
            upload_max_bytes=await integer("studio.upload_max_bytes"),
            upload_max_seconds=await integer("studio.upload_max_seconds"),
            transcript_max_seconds=await integer("studio.transcript_max_seconds"),
            agent_max_steps=await integer("studio.agent_max_steps"),
            agent_token_budget=await integer("studio.agent_token_budget"),
            max_assets_per_user_per_day=await integer("studio.max_assets_per_user_per_day"),
            transcript_daily_seconds_per_user=await integer("studio.transcript_daily_seconds_per_user"),
            transcript_cost_micros_per_minute=await integer("studio.transcript_cost_micros_per_minute"),
        )

    async def charging(self, session: AsyncSession) -> StudioCharging:
        platform = PlatformService(session, self._redis)

        async def integer(key: str) -> int:
            return integer_of(key, await platform.setting_value(key))

        return StudioCharging(
            agent_turn_credits=await integer("charging.studio_agent_turn_credits"),
            export_base_credits=await integer("charging.studio_export_base_credits"),
            export_millicredits_per_second_720p=await integer("charging.studio_export_millicredits_per_second_720p"),
            export_millicredits_per_second_1080p=await integer("charging.studio_export_millicredits_per_second_1080p"),
        )
