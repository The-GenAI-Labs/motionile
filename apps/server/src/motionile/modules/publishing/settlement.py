from collections.abc import Iterable
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.publishing.models import PublicationTarget


class PublicationSettlementHook(Protocol):
    async def __call__(self, session: AsyncSession, publication_id: UUID, *, charged: int, released: bool) -> None: ...


class PublicationSettlementHooks:
    def __init__(self) -> None:
        self._hooks: dict[str, PublicationSettlementHook] = {}

    def register(self, name: str, hook: PublicationSettlementHook) -> None:
        if name in self._hooks:
            raise ValueError(f"publication settlement hook {name!r} already exists")
        self._hooks[name] = hook

    def names(self) -> tuple[str, ...]:
        return tuple(self._hooks)

    async def settle(self, session: AsyncSession, publication_id: UUID, *, charged: int, released: bool) -> None:
        for hook in self._hooks.values():
            await hook(session, publication_id, charged=charged, released=released)


def spent_credits(targets: Iterable[PublicationTarget]) -> int:
    return sum(
        target.credits_charged if target.reservation_id is None else target.credits_reserved for target in targets
    )


publication_settlement_hooks = PublicationSettlementHooks()
