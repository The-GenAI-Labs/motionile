from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Protocol, cast
from uuid import UUID

import orjson

from motionile.core.clock import Clock
from motionile.core.redis import RedisStore

LIMIT_NAMESPACE: Final = "users.limit"
MIN_LIMIT: Final = timedelta(seconds=1)


@dataclass(frozen=True, slots=True)
class AccountLimit:
    until: datetime
    source: str


class AccountLimitLookup(Protocol):
    async def active(self, user_id: UUID) -> AccountLimit | None: ...


class AccountLimits:
    def __init__(self, store: RedisStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    def _key(self, user_id: UUID) -> str:
        return self._store.keys.key(LIMIT_NAMESPACE, user_id)

    async def apply(self, user_id: UUID, duration: timedelta, *, source: str) -> AccountLimit:
        current = await self.active(user_id)
        until = self._clock.now() + max(duration, MIN_LIMIT)
        if current is not None and current.until >= until:
            return current
        payload = orjson.dumps({"until": until.isoformat(), "source": source})
        await self._store.set(self._key(user_id), payload, ttl=until - self._clock.now())
        return AccountLimit(until, source)

    async def lift(self, user_id: UUID) -> bool:
        existed = await self.active(user_id) is not None
        await self._store.delete(self._key(user_id))
        return existed

    async def active(self, user_id: UUID) -> AccountLimit | None:
        raw = await self._store.get(self._key(user_id))
        if raw is None:
            return None
        parsed: object = orjson.loads(raw)
        if not isinstance(parsed, dict):
            return None
        data = cast("dict[str, object]", parsed)
        until_value = data.get("until")
        source_value = data.get("source")
        if not isinstance(until_value, str) or not isinstance(source_value, str):
            return None
        until = datetime.fromisoformat(until_value)
        if until <= self._clock.now():
            return None
        return AccountLimit(until, source_value)
