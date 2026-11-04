from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.support.repository import SqlContactRepository
from motionile.modules.users import purge_registry

HOOK_NAME: Final = "support"


async def purge_user_messages(_resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    await SqlContactRepository(session).delete_for_user(user_id)


def register_hooks() -> None:
    if HOOK_NAME not in purge_registry.names():
        purge_registry.register(HOOK_NAME, purge_user_messages)
