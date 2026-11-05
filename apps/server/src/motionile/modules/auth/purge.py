from typing import Final
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.auth.models import Credential, OAuthIdentity, Session
from motionile.modules.users import purge_registry

HOOK_NAME: Final = "auth"


async def purge_user_auth(_resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    await session.execute(delete(Session).where(Session.user_id == user_id))
    await session.execute(delete(OAuthIdentity).where(OAuthIdentity.user_id == user_id))
    await session.execute(delete(Credential).where(Credential.user_id == user_id))


def register_hooks() -> None:
    if HOOK_NAME not in purge_registry.names():
        purge_registry.register(HOOK_NAME, purge_user_auth)
