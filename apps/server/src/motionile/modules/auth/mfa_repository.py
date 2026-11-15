from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.modules.auth.mfa_vault import SealedSecret
from motionile.modules.auth.models import MfaFactor, MfaRecoveryCode, Session

TOTP_KIND = "totp"


class MfaRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def factor(self, user_id: UUID, *, lock: bool = False) -> MfaFactor | None:
        query = select(MfaFactor).where(MfaFactor.user_id == user_id, MfaFactor.kind == TOTP_KIND)
        if lock:
            query = query.with_for_update()
        return await self.session.scalar(query)

    async def confirmed_factor(self, user_id: UUID, *, lock: bool = False) -> MfaFactor | None:
        factor = await self.factor(user_id, lock=lock)
        return factor if factor is not None and factor.confirmed_at is not None else None

    async def enrolled(self, user_id: UUID) -> bool:
        query = select(
            select(MfaFactor.id)
            .where(MfaFactor.user_id == user_id, MfaFactor.kind == TOTP_KIND, MfaFactor.confirmed_at.is_not(None))
            .exists()
        )
        return bool(await self.session.scalar(query))

    async def save_pending(self, user_id: UUID, sealed: SealedSecret, now: datetime) -> MfaFactor:
        await self.session.execute(
            delete(MfaFactor).where(
                MfaFactor.user_id == user_id, MfaFactor.kind == TOTP_KIND, MfaFactor.confirmed_at.is_(None)
            )
        )
        factor = MfaFactor(
            id=new_id(),
            user_id=user_id,
            kind=TOTP_KIND,
            secret_ciphertext=sealed.ciphertext,
            secret_nonce=sealed.nonce,
            key_version=sealed.key_version,
            created_at=now,
            updated_at=now,
        )
        self.session.add(factor)
        await self.session.flush()
        return factor

    async def reseal(self, factor: MfaFactor, sealed: SealedSecret) -> None:
        factor.secret_ciphertext = sealed.ciphertext
        factor.secret_nonce = sealed.nonce
        factor.key_version = sealed.key_version
        await self.session.flush()

    async def record_use(self, factor: MfaFactor, step: int, now: datetime) -> None:
        if factor.confirmed_at is None:
            factor.confirmed_at = now
        factor.last_used_step = step
        await self.session.flush()

    async def delete_factor(self, user_id: UUID) -> bool:
        result = await self.session.execute(
            delete(MfaFactor).where(MfaFactor.user_id == user_id).returning(MfaFactor.id)
        )
        return result.first() is not None

    async def unused_codes(self, user_id: UUID) -> list[MfaRecoveryCode]:
        query = (
            select(MfaRecoveryCode)
            .where(MfaRecoveryCode.user_id == user_id, MfaRecoveryCode.used_at.is_(None))
            .order_by(MfaRecoveryCode.created_at, MfaRecoveryCode.id)
        )
        return list(await self.session.scalars(query))

    async def remaining_codes(self, user_id: UUID) -> int:
        query = (
            select(func.count())
            .select_from(MfaRecoveryCode)
            .where(MfaRecoveryCode.user_id == user_id, MfaRecoveryCode.used_at.is_(None))
        )
        return int(await self.session.scalar(query) or 0)

    async def replace_codes(self, user_id: UUID, hashes: Sequence[str], now: datetime) -> None:
        await self.delete_codes(user_id)
        self.session.add_all(
            [
                MfaRecoveryCode(id=new_id(), user_id=user_id, code_hash=value, created_at=now, updated_at=now)
                for value in hashes
            ]
        )
        await self.session.flush()

    async def use_code(self, user_id: UUID, code_id: UUID, now: datetime) -> bool:
        result = await self.session.execute(
            update(MfaRecoveryCode)
            .where(
                MfaRecoveryCode.id == code_id,
                MfaRecoveryCode.user_id == user_id,
                MfaRecoveryCode.used_at.is_(None),
            )
            .values(used_at=now)
            .returning(MfaRecoveryCode.id)
        )
        return result.first() is not None

    async def delete_codes(self, user_id: UUID) -> None:
        await self.session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))

    async def mark_family_verified(self, user_id: UUID, family_id: UUID, now: datetime) -> None:
        await self.session.execute(
            update(Session)
            .where(Session.user_id == user_id, Session.family_id == family_id)
            .values(mfa_verified_at=now)
        )

    async def clear_verified_sessions(self, user_id: UUID) -> None:
        await self.session.execute(
            update(Session)
            .where(Session.user_id == user_id, Session.mfa_verified_at.is_not(None))
            .values(mfa_verified_at=None)
        )


async def mfa_enrolled(session: AsyncSession, user_id: UUID) -> bool:
    return await MfaRepository(session).enrolled(user_id)
