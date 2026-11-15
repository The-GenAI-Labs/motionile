import asyncio
from datetime import datetime, timedelta
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.errors import ConflictError, RateLimitedError, UnauthorizedError
from motionile.core.security.cookies import AccessCookie, SessionCookies
from motionile.core.security.identifiers import normalize_identifier
from motionile.core.security.rbac import Principal
from motionile.modules.access import admin_mfa_required, holds_admin_permission
from motionile.modules.auth.mfa_repository import MfaRepository
from motionile.modules.auth.mfa_vault import SealedSecret
from motionile.modules.auth.models import MfaFactor
from motionile.modules.auth.recovery_codes import new_recovery_codes, normalize_recovery_code
from motionile.modules.auth.schemas import (
    MfaMethod,
    MfaStatusResponse,
    RecoveryCodesResponse,
    SessionUser,
    TotpSetupResponse,
)
from motionile.modules.auth.service import AuthService
from motionile.modules.auth.totp import encode_secret, matching_step, new_secret, provisioning_uri
from motionile.modules.users import User, UsersService

USER_FAILURE_LIMIT: Final = 10
USER_FAILURE_WINDOW: Final = timedelta(hours=1)
FALLBACK_ACCOUNT_LABEL: Final = "account"


def sealed_secret(factor: MfaFactor) -> SealedSecret:
    return SealedSecret(factor.secret_ciphertext, factor.secret_nonce, factor.key_version)


class MfaService:
    def __init__(self, auth: AuthService) -> None:
        self.auth = auth
        self.runtime = auth.runtime
        self.resources = auth.resources

    async def required(self, session: AsyncSession, user_id: UUID) -> bool:
        redis = self.resources.redis_store
        return await admin_mfa_required(session, redis) and await holds_admin_permission(session, redis, user_id)

    async def status(self, principal: Principal) -> MfaStatusResponse:
        async with self.resources.database.transaction() as session:
            user = await self.auth.principal_user(session, principal)
            repository = MfaRepository(session)
            factor = await repository.confirmed_factor(user.id)
            return MfaStatusResponse(
                enrolled=factor is not None,
                required=await self.required(session, user.id),
                recovery_codes_remaining=await repository.remaining_codes(user.id) if factor else 0,
                confirmed_at=factor.confirmed_at if factor else None,
            )

    async def setup(self, principal: Principal) -> TotpSetupResponse:
        secret = new_secret()
        async with self.resources.database.transaction() as session:
            user = await self.auth.principal_user(session, principal)
            repository = MfaRepository(session)
            existing = await repository.factor(user.id, lock=True)
            if existing is not None and existing.confirmed_at is not None:
                raise ConflictError(code="mfa_already_enrolled")
            await repository.save_pending(user.id, self.runtime.mfa_vault.seal(user.id, secret), self.now())
            label = await self.account_label(session, user)
            await self.auth.audit(session, "mfa.setup_started", user.id)
        return TotpSetupResponse(secret=encode_secret(secret), otpauth_uri=provisioning_uri(secret, label))

    async def confirm(self, principal: Principal, code: str) -> tuple[RecoveryCodesResponse, AccessCookie]:
        codes = new_recovery_codes()
        hashes = await self.hash_codes(codes)
        cookie: AccessCookie | None = None
        async with self.resources.database.transaction() as session:
            user = await self.auth.principal_user(session, principal)
            family_id = self.family_of(principal)
            repository = MfaRepository(session)
            factor = await repository.factor(user.id, lock=True)
            if factor is None:
                raise ConflictError(code="mfa_setup_required")
            if factor.confirmed_at is not None:
                raise ConflictError(code="mfa_already_enrolled")
            if await self.totp_matches(repository, factor, code):
                now = self.now()
                await repository.replace_codes(user.id, hashes, now)
                await repository.mark_family_verified(user.id, family_id, now)
                await self.auth.revoke_all(session, user.id, "logout_all", keep=family_id)
                await self.auth.notice(session, user.id, "mfa_enabled")
                await self.auth.audit(session, "mfa.enabled", user.id)
                roles = await self.auth.roles(session, user.id)
                cookie = self.auth.access_cookie(user.id, family_id, roles, mfa=True)
            else:
                await self.auth.audit(session, "mfa.confirm_failed", user.id)
        if cookie is None:
            raise UnauthorizedError(code="invalid_mfa_code")
        return RecoveryCodesResponse(recovery_codes=codes), cookie

    async def regenerate_recovery_codes(self, principal: Principal, code: str) -> RecoveryCodesResponse:
        codes = new_recovery_codes()
        hashes = await self.hash_codes(codes)
        regenerated = False
        async with self.resources.database.transaction() as session:
            user = await self.auth.principal_user(session, principal)
            repository = MfaRepository(session)
            factor = await repository.confirmed_factor(user.id, lock=True)
            if factor is None:
                raise ConflictError(code="mfa_not_enrolled")
            regenerated = await self.totp_matches(repository, factor, code)
            if regenerated:
                await repository.replace_codes(user.id, hashes, self.now())
                await self.auth.audit(session, "mfa.recovery_codes_regenerated", user.id)
            else:
                await self.auth.audit(session, "mfa.recovery_codes_failed", user.id)
        if not regenerated:
            raise UnauthorizedError(code="invalid_mfa_code")
        return RecoveryCodesResponse(recovery_codes=codes)

    async def disable(self, principal: Principal, method: MfaMethod, code: str) -> None:
        disabled = False
        async with self.resources.database.transaction() as session:
            user = await self.auth.principal_user(session, principal)
            repository = MfaRepository(session)
            factor = await repository.confirmed_factor(user.id, lock=True)
            if factor is None:
                raise ConflictError(code="mfa_not_enrolled")
            if await self.required(session, user.id):
                raise ConflictError(code="mfa_required_by_role")
            disabled = await self.second_factor_matches(repository, factor, method, code)
            if disabled:
                await self.remove_factor(repository, user.id)
                await self.auth.notice(session, user.id, "mfa_disabled")
                await self.auth.audit(session, "mfa.disabled", user.id)
            else:
                await self.auth.audit(session, "mfa.disable_failed", user.id)
        if not disabled:
            raise UnauthorizedError(code="invalid_mfa_code")

    async def verify_challenge(
        self, ticket: str | None, method: MfaMethod, code: str
    ) -> tuple[SessionUser, SessionCookies]:
        challenge = await self.runtime.mfa_tickets.read(ticket)
        await self.ensure_failure_budget(challenge.user_id)
        result: tuple[SessionUser, SessionCookies] | None = None
        async with self.resources.database.transaction() as session:
            user = await UsersService(session).get(challenge.user_id, lock=True)
            self.auth.ensure_active(user)
            repository = MfaRepository(session)
            factor = await repository.confirmed_factor(user.id, lock=True)
            if factor is None or ticket is None:
                raise UnauthorizedError(code="invalid_challenge")
            if await self.second_factor_matches(repository, factor, method, code):
                if not await self.runtime.mfa_tickets.consume(ticket, user.id):
                    raise UnauthorizedError(code="invalid_challenge")
                if method == "recovery":
                    await self.auth.notice(session, user.id, "mfa_recovery_used")
                    await self.auth.audit(session, "mfa.recovery_used", user.id)
                else:
                    await self.auth.audit(session, "mfa.verified", user.id)
                result = await self.auth.issue_session(session, user, mfa_verified_at=self.now())
            else:
                await self.auth.audit(session, "mfa.failed", user.id)
        if result is None:
            await self.record_failure(challenge.user_id)
            burned = await self.runtime.mfa_tickets.fail(ticket or "")
            raise UnauthorizedError(code="invalid_challenge" if burned else "invalid_mfa_code")
        return result

    async def admin_reset(self, actor: Principal, target_id: UUID, reason: str) -> None:
        async with self.resources.database.transaction() as session:
            repository = MfaRepository(session)
            if await repository.factor(target_id, lock=True) is None:
                raise ConflictError(code="mfa_not_enrolled")
            await self.remove_factor(repository, target_id)
            await self.auth.revoke_all(session, target_id, "admin")
            await self.auth.notice(session, target_id, "mfa_reset")
            await self.auth.admin_audit(session, "mfa.reset", actor.user_id, target_id, {"reason": reason})

    async def remove_factor(self, repository: MfaRepository, user_id: UUID) -> None:
        await repository.delete_factor(user_id)
        await repository.delete_codes(user_id)
        await repository.clear_verified_sessions(user_id)

    async def second_factor_matches(
        self, repository: MfaRepository, factor: MfaFactor, method: MfaMethod, code: str
    ) -> bool:
        if method == "recovery":
            return await self.recovery_matches(repository, factor.user_id, code)
        return await self.totp_matches(repository, factor, code)

    async def totp_matches(self, repository: MfaRepository, factor: MfaFactor, code: str) -> bool:
        vault = self.runtime.mfa_vault
        sealed = sealed_secret(factor)
        secret = vault.open(factor.user_id, sealed)
        step = matching_step(secret, code, self.now(), last_used_step=factor.last_used_step)
        if step is None:
            return False
        await repository.record_use(factor, step, self.now())
        if vault.needs_rotation(sealed):
            await repository.reseal(factor, vault.seal(factor.user_id, secret))
        return True

    async def recovery_matches(self, repository: MfaRepository, user_id: UUID, code: str) -> bool:
        normalized = normalize_recovery_code(code)
        if normalized is None:
            return False
        for candidate in await repository.unused_codes(user_id):
            if await self.runtime.passwords.verify(normalized, candidate.code_hash):
                return await repository.use_code(user_id, candidate.id, self.now())
        return False

    async def hash_codes(self, codes: list[str]) -> list[str]:
        return list(await asyncio.gather(*(self.runtime.passwords.hash(code) for code in codes)))

    async def account_label(self, session: AsyncSession, user: User) -> str:
        contacts = await UsersService(session).contacts(user.id)
        primary = next((item for item in contacts if item.is_primary and item.verified_at), None)
        return normalize_identifier(primary.value).masked if primary else FALLBACK_ACCOUNT_LABEL

    def failures_key(self, user_id: UUID) -> str:
        return self.resources.redis_store.keys.key("auth.mfa_failures", user_id)

    async def ensure_failure_budget(self, user_id: UUID) -> None:
        raw = await self.resources.redis_store.get(self.failures_key(user_id))
        if raw is not None and int(raw) >= USER_FAILURE_LIMIT:
            raise RateLimitedError(headers={"Retry-After": str(int(USER_FAILURE_WINDOW.total_seconds()))})

    async def record_failure(self, user_id: UUID) -> None:
        await self.resources.redis_store.increment(self.failures_key(user_id), ttl=USER_FAILURE_WINDOW)

    def family_of(self, principal: Principal) -> UUID:
        if principal.session_id is None:
            raise UnauthorizedError(code="unauthenticated")
        return principal.session_id

    def now(self) -> datetime:
        return self.resources.clock.now()
