from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.alerts import raise_alert
from motionile.core.clock import Clock
from motionile.core.ids import new_id
from motionile.modules.credits import (
    CreditsService,
    InsufficientCreditsError,
    ReservationAlreadyActiveError,
    ReservationNotActiveError,
    ReservationNotFoundError,
    ReserveCommand,
)
from motionile.modules.publishing.domain import TARGET_CREDIT_REF_TYPE
from motionile.modules.publishing.models import PublicationTarget

RESERVATION_LOST_ALERT: Final = "publishing.reservation_lost"
IMMEDIATE_TTL: Final = timedelta(days=3)
SCHEDULED_GRACE: Final = timedelta(days=3)

logger = structlog.get_logger(__name__)


def reserve_key(target_id: UUID) -> str:
    return f"{TARGET_CREDIT_REF_TYPE}:{target_id}:reserve:{new_id()}"


def commit_key(target_id: UUID, reservation_id: UUID) -> str:
    return f"{TARGET_CREDIT_REF_TYPE}:{target_id}:commit:{reservation_id}"


def release_key(target_id: UUID, reservation_id: UUID) -> str:
    return f"{TARGET_CREDIT_REF_TYPE}:{target_id}:release:{reservation_id}"


class TargetCredits:
    def __init__(self, ledger: CreditsService, clock: Clock) -> None:
        self._credits = ledger
        self._clock = clock

    async def available(self, session: AsyncSession, user_id: UUID) -> int:
        return (await self._credits.wallet(session, user_id)).available

    def reservation_ttl(self, scheduled_at: datetime | None) -> timedelta:
        if scheduled_at is None:
            return IMMEDIATE_TTL
        return max(scheduled_at - self._clock.now(), timedelta(0)) + SCHEDULED_GRACE

    async def reserve(
        self, session: AsyncSession, user_id: UUID, target_id: UUID, amount: int, ttl: timedelta
    ) -> UUID | None:
        if amount <= 0:
            return None
        result = await self._credits.reserve(
            session, ReserveCommand(user_id, amount, TARGET_CREDIT_REF_TYPE, target_id, reserve_key(target_id), ttl)
        )
        return result.id

    async def commit(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> int:
        reservation = await self._credits.active_reservation(
            session, user_id, TARGET_CREDIT_REF_TYPE, target.id, for_update=True
        )
        if reservation is None:
            if target.credits_reserved > 0:
                raise_alert(RESERVATION_LOST_ALERT, target_id=str(target.id))
            return 0
        try:
            await self._credits.commit(
                session, reservation.id, reservation.amount, commit_key(target.id, reservation.id)
            )
        except (ReservationNotActiveError, ReservationNotFoundError):
            raise_alert(RESERVATION_LOST_ALERT, target_id=str(target.id))
            return 0
        return reservation.amount

    async def release(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> int:
        reservation = await self._credits.active_reservation(
            session, user_id, TARGET_CREDIT_REF_TYPE, target.id, for_update=True
        )
        if reservation is None:
            return 0
        try:
            await self._credits.release(session, reservation.id, release_key(target.id, reservation.id))
        except (ReservationNotActiveError, ReservationNotFoundError):
            return 0
        return reservation.amount

    async def settle(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> int:
        active = await self._credits.active_reservation(session, user_id, TARGET_CREDIT_REF_TYPE, target.id)
        if active is None:
            return await self.charge_late(session, user_id, target)
        return await self.commit(session, user_id, target)

    async def ensure(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> bool:
        if target.credits_reserved <= 0:
            return True
        existing = await self._credits.active_reservation(session, user_id, TARGET_CREDIT_REF_TYPE, target.id)
        if existing is not None:
            return True
        try:
            await self.reserve(session, user_id, target.id, target.credits_reserved, IMMEDIATE_TTL)
        except InsufficientCreditsError:
            return False
        return True

    async def charge_late(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> int:
        if target.credits_reserved <= 0:
            return 0
        try:
            await self.reserve(session, user_id, target.id, target.credits_reserved, IMMEDIATE_TTL)
        except ReservationAlreadyActiveError:
            logger.info("publishing.late_charge_reuses_reservation", target_id=str(target.id))
        except InsufficientCreditsError:
            logger.warning("publishing.late_charge_skipped", target_id=str(target.id))
            return 0
        return await self.commit(session, user_id, target)
