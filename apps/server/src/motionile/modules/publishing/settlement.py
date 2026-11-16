from collections.abc import Iterable, Mapping
from datetime import datetime
from types import MappingProxyType
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.publishing.models import PublicationTarget

NO_CHARGES: Final[Mapping[UUID, int]] = MappingProxyType({})


class PublicationSettlementHook(Protocol):
    async def __call__(self, session: AsyncSession, publication_id: UUID, *, charged: int, released: bool) -> None: ...


class TargetSpendHook(Protocol):
    async def requeued(
        self, session: AsyncSession, publication_id: UUID, target_id: UUID, *, amount: int, at: datetime
    ) -> None: ...

    async def settled(self, session: AsyncSession, publication_id: UUID, charges: Mapping[UUID, int]) -> None: ...


class PublicationSettlementHooks:
    def __init__(self) -> None:
        self._hooks: dict[str, PublicationSettlementHook] = {}
        self._targets: dict[str, TargetSpendHook] = {}

    def register(self, name: str, hook: PublicationSettlementHook) -> None:
        if name in self._hooks:
            raise ValueError(f"publication settlement hook {name!r} already exists")
        self._hooks[name] = hook

    def register_targets(self, name: str, hook: TargetSpendHook) -> None:
        if name in self._targets:
            raise ValueError(f"target spend hook {name!r} already exists")
        self._targets[name] = hook

    def names(self) -> tuple[str, ...]:
        return tuple(self._hooks)

    def target_names(self) -> tuple[str, ...]:
        return tuple(self._targets)

    async def settle(
        self,
        session: AsyncSession,
        publication_id: UUID,
        *,
        charged: int,
        released: bool,
        charges: Mapping[UUID, int] = NO_CHARGES,
    ) -> None:
        for hook in self._hooks.values():
            await hook(session, publication_id, charged=charged, released=released)
        for target_hook in self._targets.values():
            await target_hook.settled(session, publication_id, charges)

    async def requeued(
        self, session: AsyncSession, publication_id: UUID, target_id: UUID, *, amount: int, at: datetime
    ) -> None:
        for hook in self._targets.values():
            await hook.requeued(session, publication_id, target_id, amount=amount, at=at)


def target_spend(target: PublicationTarget) -> int:
    return target.credits_charged if target.reservation_id is None else target.credits_reserved


def spent_credits(targets: Iterable[PublicationTarget]) -> int:
    return sum(target_spend(target) for target in targets)


def target_charges(targets: Iterable[PublicationTarget]) -> dict[UUID, int]:
    return {target.id: target_spend(target) for target in targets}


publication_settlement_hooks = PublicationSettlementHooks()
