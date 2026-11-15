from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.errors import ConflictError, UnauthorizedError
from motionile.core.security.identifiers import Identifier, normalize_identifier
from motionile.core.security.rbac import Principal
from motionile.core.security.reauthentication import REAUTHENTICATION_MAX_AGE, RecentAuthentication
from motionile.modules.auth.mfa_repository import MfaRepository
from motionile.modules.auth.mfa_service import MfaService
from motionile.modules.auth.repository import AuthRepository
from motionile.modules.auth.schemas import (
    ChallengeResponse,
    ReauthenticateRequest,
    ReauthenticationMethod,
    ReauthenticationResponse,
    ReauthenticationStatusResponse,
)
from motionile.modules.auth.service import AuthService
from motionile.modules.users import User, UsersService

FAILURE_CODES: dict[ReauthenticationMethod, str] = {
    "password": "invalid_credentials",
    "totp": "invalid_mfa_code",
    "otp": "invalid_challenge",
}


class ReauthenticationService:
    def __init__(self, auth: AuthService) -> None:
        self.auth = auth
        self.runtime = auth.runtime
        self.resources = auth.resources
        self.mfa = MfaService(auth)

    async def status(self, principal: Principal) -> ReauthenticationStatusResponse:
        family_id = self.mfa.family_of(principal)
        async with self.resources.database.transaction() as session:
            user = await self.auth.principal_user(session, principal)
            contact = await self.otp_contact(session, user.id)
            methods = await self.methods(session, user.id, contact)
        recent = await self.runtime.recent_authentications.current(family_id)
        return ReauthenticationStatusResponse(
            methods=methods,
            otp_destination=contact.masked if contact else None,
            authenticated_at=recent.at if recent else None,
            expires_at=recent.expires_at if recent else None,
            max_age_seconds=int(REAUTHENTICATION_MAX_AGE.total_seconds()),
        )

    async def methods(
        self, session: AsyncSession, user_id: UUID, contact: Identifier | None
    ) -> list[ReauthenticationMethod]:
        available: list[ReauthenticationMethod] = []
        if await AuthRepository(session).credential(user_id) is not None:
            available.append("password")
        if await MfaRepository(session).confirmed_factor(user_id) is not None:
            available.append("totp")
        if contact is not None:
            available.append("otp")
        return available

    async def otp_contact(self, session: AsyncSession, user_id: UUID) -> Identifier | None:
        contacts = await UsersService(session).contacts(user_id)
        primary = [item for item in contacts if item.is_primary and item.verified_at]
        chosen = next((item for item in primary if item.kind == "email"), primary[0] if primary else None)
        return normalize_identifier(chosen.value) if chosen else None

    async def request_code(self, principal: Principal) -> tuple[str, ChallengeResponse]:
        async with self.resources.database.transaction() as session:
            user = await self.auth.principal_user(session, principal)
            contact = await self.otp_contact(session, user.id)
            if contact is None:
                raise ConflictError(code="verified_contact_required")
            result = await self.auth.challenge(session, "reauthenticate", contact, user.id)
            await self.auth.audit(session, "reauthentication.code_requested", user.id)
        return result

    async def confirm(
        self, principal: Principal, request: ReauthenticateRequest, ticket: str | None
    ) -> ReauthenticationResponse:
        family_id = self.mfa.family_of(principal)
        challenged_user = await self.verified_otp_user(request, ticket)
        recent: RecentAuthentication | None = None
        async with self.resources.database.transaction() as session:
            user = await self.auth.principal_user(session, principal)
            if await self.proven(session, user, request, challenged_user):
                recent = await self.runtime.recent_authentications.record(family_id, request.method)
                await self.auth.audit(session, "reauthenticated", user.id, {"method": request.method})
            else:
                await self.auth.audit(session, "reauthentication_failed", user.id, {"method": request.method})
        if recent is None:
            raise UnauthorizedError(code=FAILURE_CODES[request.method])
        return ReauthenticationResponse(authenticated_at=recent.at, expires_at=recent.expires_at)

    async def verified_otp_user(self, request: ReauthenticateRequest, ticket: str | None) -> UUID | None:
        if request.method != "otp" or request.code is None:
            return None
        challenge = await self.runtime.otp.verify(ticket, "reauthenticate", request.code)
        return challenge.user_id

    async def proven(
        self, session: AsyncSession, user: User, request: ReauthenticateRequest, challenged_user: UUID | None
    ) -> bool:
        if request.method == "password" and request.password is not None:
            credential = await AuthRepository(session).credential(user.id)
            return await self.runtime.passwords.verify(
                request.password.get_secret_value(), credential.password_hash if credential else None
            )
        if request.method == "totp" and request.code is not None:
            code = request.code
            repository = MfaRepository(session)
            factor = await repository.confirmed_factor(user.id, lock=True)
            if factor is None:
                raise ConflictError(code="mfa_not_enrolled")
            return await self.mfa.counted_check(user.id, lambda: self.mfa.totp_matches(repository, factor, code))
        return challenged_user is not None and challenged_user == user.id
