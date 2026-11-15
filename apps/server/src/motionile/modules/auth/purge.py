from typing import Final
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.auth.models import Credential, MfaFactor, MfaRecoveryCode, OAuthIdentity, Session
from motionile.modules.users import export_registry, purge_registry

HOOK_NAME: Final = "auth"
MFA_EXPORT_NAME: Final = "mfa"


async def purge_user_auth(_resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    await session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))
    await session.execute(delete(MfaFactor).where(MfaFactor.user_id == user_id))
    await session.execute(delete(Session).where(Session.user_id == user_id))
    await session.execute(delete(OAuthIdentity).where(OAuthIdentity.user_id == user_id))
    await session.execute(delete(Credential).where(Credential.user_id == user_id))


async def export_user_mfa(session: AsyncSession, user_id: UUID) -> object:
    confirmed_at = await session.scalar(
        select(MfaFactor.confirmed_at).where(MfaFactor.user_id == user_id, MfaFactor.confirmed_at.is_not(None))
    )
    return {"enrolled": confirmed_at is not None, "confirmed_at": confirmed_at.isoformat() if confirmed_at else None}


def register_hooks() -> None:
    if HOOK_NAME not in purge_registry.names():
        purge_registry.register(HOOK_NAME, purge_user_auth)
        export_registry.register(MFA_EXPORT_NAME, export_user_mfa)
