from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Literal
from uuid import UUID

from pydantic import BaseModel, ValidationError

from motionile.core.clock import Clock
from motionile.core.errors import ForbiddenError, UnauthorizedError
from motionile.core.redis import RedisStore
from motionile.core.security.rbac import Principal

REAUTHENTICATION_MAX_AGE: Final = timedelta(minutes=10)
REAUTHENTICATION_NAMESPACE: Final = "auth.reauthenticated"

ReauthenticationProof = Literal["sign_in", "password", "totp", "otp"]


class ReauthenticationRequiredError(ForbiddenError):
    default_code = "reauthentication_required"
    title = "Confirm it is you"

    def __init__(self) -> None:
        super().__init__(
            "Confirm your identity again to continue. This change needs a sign-in, password, authenticator code "
            "or emailed code from the last 10 minutes.",
            extensions={"maxAgeSeconds": int(REAUTHENTICATION_MAX_AGE.total_seconds())},
        )


class StoredAuthentication(BaseModel):
    at: datetime
    proof: ReauthenticationProof


@dataclass(frozen=True)
class RecentAuthentication:
    at: datetime
    proof: ReauthenticationProof

    @property
    def expires_at(self) -> datetime:
        return self.at + REAUTHENTICATION_MAX_AGE


class RecentAuthentications:
    def __init__(self, store: RedisStore, clock: Clock) -> None:
        self.store = store
        self.clock = clock

    def key(self, family_id: UUID) -> str:
        return self.store.keys.key(REAUTHENTICATION_NAMESPACE, family_id)

    async def record(self, family_id: UUID, proof: ReauthenticationProof) -> RecentAuthentication:
        recent = RecentAuthentication(at=self.clock.now(), proof=proof)
        stored = StoredAuthentication(at=recent.at, proof=proof)
        await self.store.set(self.key(family_id), stored.model_dump_json(), ttl=REAUTHENTICATION_MAX_AGE)
        return recent

    async def current(self, family_id: UUID) -> RecentAuthentication | None:
        raw = await self.store.get(self.key(family_id))
        if raw is None:
            return None
        try:
            stored = StoredAuthentication.model_validate_json(raw)
        except ValidationError:
            return None
        recent = RecentAuthentication(at=stored.at, proof=stored.proof)
        return recent if recent.expires_at > self.clock.now() else None

    async def require(self, principal: Principal) -> RecentAuthentication:
        return await self.require_family(principal.session_id)

    async def require_family(self, family_id: UUID | None) -> RecentAuthentication:
        if family_id is None:
            raise UnauthorizedError(code="unauthenticated")
        recent = await self.current(family_id)
        if recent is None:
            raise ReauthenticationRequiredError
        return recent

    async def forget(self, family_id: UUID) -> None:
        await self.store.delete(self.key(family_id))
