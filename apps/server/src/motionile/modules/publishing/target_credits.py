from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.alerts import raise_alert
from motionile.core.clock import Clock
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.credits import (
    CreditsService,
    InsufficientCreditsError,
    ReservationAlreadyActiveError,
    ReservationNotActiveError,
    ReservationNotFoundError,
    ReserveCommand,
)
from motionile.modules.publishing.checkpoints import (
    CREDITS_KEY,
    RESERVE_GENERATION_KEY,
    UNCOLLECTED_KEY,
    CreditSplit,
    next_generation,
    render_started,
    split_of,
)
from motionile.modules.publishing.domain import TARGET_CREDIT_REF_TYPE
from motionile.modules.publishing.models import PublicationTarget

RESERVATION_LOST_ALERT: Final = "publishing.reservation_lost"
UNCOLLECTED_ALERT: Final = "publishing.credits_uncollected"
IMMEDIATE_TTL: Final = timedelta(days=3)
SCHEDULED_GRACE: Final = timedelta(days=3)
EXTENSION_MARGIN: Final = timedelta(days=1)
RELEASED_VALUES: Final[dict[str, Any]] = {"credits_reserved": 0, "reservation_id": None}

logger = structlog.get_logger(__name__)

type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[UUID]]


def reserve_key(target_id: UUID, label: str) -> str:
    return f"{TARGET_CREDIT_REF_TYPE}:{target_id}:reserve:{label}"


def commit_key(target_id: UUID, reservation_id: UUID) -> str:
    return f"{TARGET_CREDIT_REF_TYPE}:{target_id}:commit:{reservation_id}"


def release_key(target_id: UUID, reservation_id: UUID) -> str:
    return f"{TARGET_CREDIT_REF_TYPE}:{target_id}:release:{reservation_id}"


def split_state(state: dict[str, Any], split: CreditSplit) -> dict[str, Any]:
    return {**state, CREDITS_KEY: {"platform": split.platform, "render": split.render}}


def charge_for(target: PublicationTarget) -> int:
    split = split_of(target.state, target.credits_reserved)
    return split.platform + (split.render if render_started(target.state) else 0)


@dataclass(frozen=True, slots=True)
class Hold:
    reservation_id: UUID | None
    state: dict[str, Any]

    def values(self, amount: int) -> dict[str, Any]:
        return {"credits_reserved": amount, "reservation_id": self.reservation_id, "state": self.state}


@dataclass(frozen=True, slots=True)
class Ensured:
    ok: bool
    hold: Hold | None = None


@dataclass(frozen=True, slots=True)
class Settlement:
    charged: int
    uncollected: int = 0

    def values(self, target: PublicationTarget) -> dict[str, Any]:
        state = {key: value for key, value in target.state.items() if key != UNCOLLECTED_KEY}
        if self.uncollected:
            state[UNCOLLECTED_KEY] = self.uncollected
        return {
            "credits_charged": self.charged,
            "credits_reserved": self.charged,
            "reservation_id": None,
            "state": state,
        }


class TargetCredits:
    def __init__(self, ledger: CreditsService, clock: Clock, audit: AuditRecorder = record) -> None:
        self._credits = ledger
        self._clock = clock
        self._audit = audit

    async def available(self, session: AsyncSession, user_id: UUID) -> int:
        return (await self._credits.wallet(session, user_id)).available

    def reservation_ttl(self, scheduled_at: datetime | None) -> timedelta:
        if scheduled_at is None:
            return IMMEDIATE_TTL
        return max(scheduled_at - self._clock.now(), timedelta(0)) + SCHEDULED_GRACE

    async def hold(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        user_id: UUID,
        target_id: UUID,
        base: dict[str, Any],
        split: CreditSplit,
        ttl: timedelta,
    ) -> Hold:
        state = split_state(dict(base), split)
        if split.total <= 0:
            return Hold(None, state)
        generation = next_generation(base)
        result = await self._credits.reserve(
            session,
            ReserveCommand(
                user_id,
                split.total,
                TARGET_CREDIT_REF_TYPE,
                target_id,
                reserve_key(target_id, str(generation)),
                ttl,
            ),
        )
        return Hold(result.id, {**state, RESERVE_GENERATION_KEY: generation})

    async def commit(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> int:
        return await self._commit(session, user_id, target.id, charge_for(target))

    async def _commit(self, session: AsyncSession, user_id: UUID, target_id: UUID, wanted: int) -> int:
        reservation = await self._credits.active_reservation(session, user_id, TARGET_CREDIT_REF_TYPE, target_id)
        if reservation is None:
            raise_alert(RESERVATION_LOST_ALERT, target_id=str(target_id))
            return 0
        charge = min(wanted, reservation.amount)
        try:
            await self._credits.commit(session, reservation.id, charge, commit_key(target_id, reservation.id))
        except (ReservationNotActiveError, ReservationNotFoundError):
            raise_alert(RESERVATION_LOST_ALERT, target_id=str(target_id))
            return 0
        return charge

    async def release(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> int:
        reservation = await self._credits.active_reservation(session, user_id, TARGET_CREDIT_REF_TYPE, target.id)
        if reservation is None:
            return 0
        try:
            await self._credits.release(session, reservation.id, release_key(target.id, reservation.id))
        except (ReservationNotActiveError, ReservationNotFoundError):
            return 0
        return reservation.amount

    async def settle(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> Settlement:
        active = await self._credits.active_reservation(session, user_id, TARGET_CREDIT_REF_TYPE, target.id)
        if active is None:
            return await self.charge_late(session, user_id, target)
        return Settlement(await self.commit(session, user_id, target))

    async def ensure(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> Ensured:
        if target.credits_reserved <= 0:
            return Ensured(True)
        existing = await self._credits.active_reservation(session, user_id, TARGET_CREDIT_REF_TYPE, target.id)
        if existing is not None:
            return Ensured(True)
        try:
            hold = await self.hold(
                session,
                user_id,
                target.id,
                target.state,
                split_of(target.state, target.credits_reserved),
                IMMEDIATE_TTL,
            )
        except InsufficientCreditsError:
            return Ensured(False)
        return Ensured(True, hold)

    async def extend(
        self, session: AsyncSession, user_id: UUID, target: PublicationTarget, wait: timedelta
    ) -> Hold | None:
        needed = wait + EXTENSION_MARGIN
        reservation = await self._credits.active_reservation(session, user_id, TARGET_CREDIT_REF_TYPE, target.id)
        if reservation is not None and reservation.expires_at - self._clock.now() >= needed:
            return None
        split = split_of(target.state, target.credits_reserved)
        if split.total <= 0:
            return None
        if reservation is not None:
            await self.release(session, user_id, target)
        try:
            return await self.hold(session, user_id, target.id, target.state, split, needed + IMMEDIATE_TTL)
        except InsufficientCreditsError:
            logger.warning("publishing.reservation_not_extended", target_id=str(target.id))
            return None

    async def charge_late(self, session: AsyncSession, user_id: UUID, target: PublicationTarget) -> Settlement:
        charge = charge_for(target)
        if charge <= 0:
            return Settlement(0)
        try:
            await self._credits.reserve(
                session,
                ReserveCommand(
                    user_id, charge, TARGET_CREDIT_REF_TYPE, target.id, reserve_key(target.id, "late"), IMMEDIATE_TTL
                ),
            )
        except ReservationAlreadyActiveError:
            logger.info("publishing.late_charge_reuses_reservation", target_id=str(target.id))
        except InsufficientCreditsError:
            await self._uncollected(session, user_id, target, charge)
            return Settlement(0, charge)
        return Settlement(await self._commit(session, user_id, target.id, charge))

    async def _uncollected(self, session: AsyncSession, user_id: UUID, target: PublicationTarget, amount: int) -> None:
        raise_alert(UNCOLLECTED_ALERT, target_id=str(target.id), amount=amount)
        await self._audit(
            session,
            AuditEvent(
                action="publishing.credits_uncollected",
                actor_type=ActorType.SYSTEM,
                actor_user_id=user_id,
                target_type="publication_target",
                target_id=str(target.id),
                metadata={"platform": target.platform, "amount": amount},
            ),
            None,
        )
