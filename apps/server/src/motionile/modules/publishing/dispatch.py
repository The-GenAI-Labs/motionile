from datetime import timedelta
from uuid import UUID

from procrastinate.types import JSONValue
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.db import after_commit
from motionile.core.tasks.registry import RegisteredTask

LOCK_PREFIX = "publication-target"


class ProcrastinateDispatch:
    def run(
        self,
        session: AsyncSession,
        user_id: UUID,
        publication_id: UUID,
        target_id: UUID,
        *,
        delay: timedelta | None = None,
    ) -> None:
        from motionile.modules.publishing.engine_tasks import run_target  # noqa: PLC0415

        self._enqueue(session, run_target, user_id, publication_id, target_id, delay)

    def reconcile(
        self,
        session: AsyncSession,
        user_id: UUID,
        publication_id: UUID,
        target_id: UUID,
        *,
        delay: timedelta | None = None,
    ) -> None:
        from motionile.modules.publishing.engine_tasks import reconcile_target  # noqa: PLC0415

        self._enqueue(session, reconcile_target, user_id, publication_id, target_id, delay)

    @staticmethod
    def _enqueue(  # noqa: PLR0913, PLR0917
        session: AsyncSession,
        registered: RegisteredTask,
        user_id: UUID,
        publication_id: UUID,
        target_id: UUID,
        delay: timedelta | None,
    ) -> None:
        arguments: dict[str, JSONValue] = {
            "user_id": str(user_id),
            "publication_id": str(publication_id),
            "target_id": str(target_id),
        }
        seconds = int(delay.total_seconds()) if delay is not None and delay.total_seconds() >= 1 else 0

        async def enqueue() -> None:
            lock = f"{LOCK_PREFIX}:{target_id}"
            configured = (
                registered.configure(lock=lock, schedule_in={"seconds": seconds})
                if seconds
                else registered.configure(lock=lock)
            )
            await configured.defer_async(**arguments)

        after_commit(session, enqueue)
