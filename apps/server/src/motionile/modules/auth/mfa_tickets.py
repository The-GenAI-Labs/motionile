from datetime import timedelta
from typing import Final
from uuid import UUID

from pydantic import BaseModel

from motionile.core.errors import UnauthorizedError
from motionile.core.redis import RedisStore
from motionile.core.security.tokens import random_token, token_hash

MFA_TICKET_TTL: Final = timedelta(minutes=5)
MAX_TICKET_ATTEMPTS: Final = 5
MAX_TICKET_LENGTH: Final = 128


class MfaTicket(BaseModel):
    user_id: UUID


class MfaTickets:
    def __init__(self, store: RedisStore) -> None:
        self.store = store

    def ticket_key(self, value: str) -> str:
        return self.store.keys.key("auth.mfa_ticket", token_hash(value).hex())

    def attempts_key(self, value: str) -> str:
        return self.store.keys.key("auth.mfa_attempts", token_hash(value).hex())

    async def issue(self, user_id: UUID) -> str:
        value = random_token()
        await self.store.set(self.ticket_key(value), MfaTicket(user_id=user_id).model_dump_json(), ttl=MFA_TICKET_TTL)
        return value

    async def read(self, value: str | None) -> MfaTicket:
        if not value or len(value) > MAX_TICKET_LENGTH:
            raise UnauthorizedError(code="invalid_challenge")
        raw = await self.store.get(self.ticket_key(value))
        if raw is None:
            raise UnauthorizedError(code="invalid_challenge")
        return MfaTicket.model_validate_json(raw)

    async def fail(self, value: str) -> bool:
        attempts = await self.store.increment(self.attempts_key(value), ttl=MFA_TICKET_TTL)
        if attempts < MAX_TICKET_ATTEMPTS:
            return False
        await self.store.delete(self.ticket_key(value))
        await self.store.delete(self.attempts_key(value))
        return True

    async def consume(self, value: str, user_id: UUID) -> bool:
        raw = await self.store.take(self.ticket_key(value))
        await self.store.delete(self.attempts_key(value))
        return raw is not None and MfaTicket.model_validate_json(raw).user_id == user_id
