from collections.abc import Awaitable, Callable
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources

type PurgeHook = Callable[[Resources, AsyncSession, UUID], Awaitable[None]]
type RetentionHold = Callable[[AsyncSession, UUID, datetime], Awaitable[bool]]


class PurgeRegistry:
    def __init__(self) -> None:
        self._hooks: dict[str, PurgeHook] = {}
        self._holds: dict[str, RetentionHold] = {}

    def register(self, name: str, hook: PurgeHook) -> None:
        if name in self._hooks:
            raise ValueError(f"purge hook {name!r} already exists")
        self._hooks[name] = hook

    def register_hold(self, name: str, hold: RetentionHold) -> None:
        if name in self._holds:
            raise ValueError(f"retention hold {name!r} already exists")
        self._holds[name] = hold

    def names(self) -> tuple[str, ...]:
        return tuple(self._hooks)

    def hold_names(self) -> tuple[str, ...]:
        return tuple(self._holds)

    async def run(self, resources: Resources, session: AsyncSession, user_id: UUID) -> None:
        for hook in self._hooks.values():
            await hook(resources, session, user_id)

    async def held(self, session: AsyncSession, user_id: UUID, now: datetime) -> bool:
        for hold in self._holds.values():
            if await hold(session, user_id, now):
                return True
        return False


purge_registry = PurgeRegistry()
