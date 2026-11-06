from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisKeyBuilder
from motionile.engine.safety import SubjectType

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class KeyValueStore(Protocol):
    keys: RedisKeyBuilder

    async def set(self, key: str, value: bytes | str, *, ttl: timedelta) -> None: ...

    async def set_if_absent(self, key: str, value: bytes | str, *, ttl: timedelta) -> bool: ...

    async def get(self, key: str) -> bytes | None: ...

    async def delete(self, key: str) -> None: ...


class AudioScreen(Protocol):
    async def screen_audio(self, user_id: UUID, subject_type: SubjectType, data: bytes) -> None: ...

    async def screen_transcript(self, user_id: UUID, subject_type: SubjectType, text: str) -> None: ...
