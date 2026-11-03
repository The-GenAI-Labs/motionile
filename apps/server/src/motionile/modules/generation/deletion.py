from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession


class JobDeletionHook(Protocol):
    async def check(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> None: ...

    async def cleanup(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> None: ...


class JobDeletionHooks:
    def __init__(self) -> None:
        self._hooks: dict[str, JobDeletionHook] = {}

    def register(self, name: str, hook: JobDeletionHook) -> None:
        if name in self._hooks:
            raise ValueError(f"job deletion hook {name!r} already exists")
        self._hooks[name] = hook

    def names(self) -> tuple[str, ...]:
        return tuple(self._hooks)

    async def check(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> None:
        for hook in self._hooks.values():
            await hook.check(session, user_id, job_id)

    async def cleanup(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> None:
        for hook in self._hooks.values():
            await hook.cleanup(session, user_id, job_id)


job_deletion_hooks = JobDeletionHooks()
