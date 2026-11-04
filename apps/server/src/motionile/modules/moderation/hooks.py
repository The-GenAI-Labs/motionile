from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.moderation.repository import SqlReportRepository
from motionile.modules.users import purge_registry

HOOK_NAME: Final = "moderation"


async def purge_reporter(_resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    await SqlReportRepository(session).forget_reporter(user_id)


def register_hooks() -> None:
    if HOOK_NAME not in purge_registry.names():
        purge_registry.register(HOOK_NAME, purge_reporter)
