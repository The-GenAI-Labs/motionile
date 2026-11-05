from collections.abc import Awaitable, Callable
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

type ReservationHook = Callable[[AsyncSession, UUID, int], Awaitable[None]]


class JobSettlementHook(Protocol):
    async def __call__(self, session: AsyncSession, job_id: UUID, *, charged: int | None, released: bool) -> None: ...


class JobSettlementHooks:
    def __init__(self) -> None:
        self._hooks: dict[str, JobSettlementHook] = {}

    def register(self, name: str, hook: JobSettlementHook) -> None:
        if name in self._hooks:
            raise ValueError(f"job settlement hook {name!r} already exists")
        self._hooks[name] = hook

    def names(self) -> tuple[str, ...]:
        return tuple(self._hooks)

    async def settle(self, session: AsyncSession, job_id: UUID, *, charged: int | None, released: bool) -> None:
        for hook in self._hooks.values():
            await hook(session, job_id, charged=charged, released=released)


job_settlement_hooks = JobSettlementHooks()
