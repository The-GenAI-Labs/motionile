import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Final, Protocol

from motionile.core.redis import RedisKeyBuilder

PENDING_NAMESPACE: Final = "safety.hive_pending"
RESULT_NAMESPACE: Final = "safety.hive_result"
PENDING_MARKER: Final = "1"
RESULT_TTL: Final = timedelta(minutes=5)
POLL_SECONDS: Final = 0.5

type Sleep = Callable[[float], Awaitable[None]]
type Monotonic = Callable[[], float]


class InboxStore(Protocol):
    keys: RedisKeyBuilder

    async def set(self, key: str, value: bytes | str, *, ttl: timedelta) -> None: ...

    async def take(self, key: str) -> bytes | None: ...

    async def delete(self, key: str) -> None: ...


class RedisHiveInbox:
    def __init__(
        self,
        store: InboxStore,
        *,
        poll_seconds: float = POLL_SECONDS,
        sleep: Sleep = asyncio.sleep,
        monotonic: Monotonic = time.monotonic,
    ) -> None:
        if poll_seconds <= 0:
            raise ValueError("the inbox poll interval must be positive")
        self._store = store
        self._poll_seconds = poll_seconds
        self._sleep = sleep
        self._monotonic = monotonic

    def _pending(self, correlation_id: str) -> str:
        return self._store.keys.key(PENDING_NAMESPACE, correlation_id)

    def _result(self, correlation_id: str) -> str:
        return self._store.keys.key(RESULT_NAMESPACE, correlation_id)

    async def expect(self, correlation_id: str, ttl_seconds: int) -> None:
        await self._store.set(self._pending(correlation_id), PENDING_MARKER, ttl=timedelta(seconds=ttl_seconds))

    async def receive(self, correlation_id: str, timeout_seconds: float) -> bytes | None:
        deadline = self._monotonic() + timeout_seconds
        key = self._result(correlation_id)
        while True:
            body = await self._store.take(key)
            if body is not None:
                return body
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                return None
            await self._sleep(min(self._poll_seconds, remaining))

    async def discard(self, correlation_id: str) -> None:
        await self._store.delete(self._pending(correlation_id))
        await self._store.delete(self._result(correlation_id))

    async def deliver(self, correlation_id: str, body: bytes) -> bool:
        if await self._store.take(self._pending(correlation_id)) is None:
            return False
        await self._store.set(self._result(correlation_id), body, ttl=RESULT_TTL)
        return True
