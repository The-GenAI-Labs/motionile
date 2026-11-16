from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.platform import PlatformService

WELCOME_SETTING: Final = "onboarding.welcome_credits"
BANNER_GRANT_WINDOW: Final = timedelta(days=30)

type WelcomeGrant = Callable[[AsyncSession, UUID, int, str], Awaitable[bool]]
type AmountReader = Callable[[AsyncSession], Awaitable[int]]

logger = structlog.get_logger(__name__)


def welcome_key(user_id: UUID) -> str:
    return f"welcome:{user_id}"


def platform_amount(resources: Resources) -> AmountReader:
    async def read(session: AsyncSession) -> int:
        value = await PlatformService(session, resources.redis_store).setting_value(WELCOME_SETTING)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"setting {WELCOME_SETTING} is not an integer")
        return value

    return read


def credits_grant(resources: Resources) -> WelcomeGrant:
    async def grant(session: AsyncSession, user_id: UUID, amount: int, key: str) -> bool:
        from motionile.modules.credits import (  # noqa: PLC0415
            CreditsService,
            GrantCommand,
            IdempotencyKeyConflictError,
        )

        service = CreditsService(resources.clock, resources.settings.billing)
        try:
            await service.grant(
                session, GrantCommand(user_id, amount, "promo", key, metadata={"reason": "welcome_credits"})
            )
        except IdempotencyKeyConflictError:
            return False
        return True

    return grant


class WelcomeCredits:
    def __init__(self, amount: AmountReader, grant: WelcomeGrant) -> None:
        self._amount = amount
        self._grant = grant

    async def grant_once(self, session: AsyncSession, user_id: UUID) -> int:
        amount = await self._amount(session)
        if amount <= 0:
            return 0
        if not await self._grant(session, user_id, amount, welcome_key(user_id)):
            return 0
        logger.info("users.welcome_credits_granted", credits=amount)
        return amount


@dataclass(frozen=True, slots=True)
class BannerGrant:
    id: UUID
    created_at: datetime


async def banner_grant(
    resources: Resources, session: AsyncSession, user_id: UUID, entry_id: UUID
) -> BannerGrant | None:
    from motionile.modules.credits import CreditsService  # noqa: PLC0415

    service = CreditsService(resources.clock, resources.settings.billing)
    created_at = await service.owned_promo_grant_time(session, user_id, entry_id)
    return BannerGrant(entry_id, created_at) if created_at is not None else None


def welcome_credits_for(resources: Resources) -> WelcomeCredits:
    return WelcomeCredits(platform_amount(resources), credits_grant(resources))
