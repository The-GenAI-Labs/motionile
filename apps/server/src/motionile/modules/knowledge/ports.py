from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.http.safe_client import SafeResponse
from motionile.core.redis import RedisKeyBuilder
from motionile.modules.knowledge.domain import KnowledgeLimits, RetrievalLimits

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type Sleep = Callable[[float], Awaitable[None]]


class KeyValueStore(Protocol):
    keys: RedisKeyBuilder

    async def set(self, key: str, value: bytes | str, *, ttl: timedelta) -> None: ...

    async def get(self, key: str) -> bytes | None: ...


class HttpGetter(Protocol):
    async def get(
        self, url: str, *, headers: dict[str, str] | None = None, max_bytes: int | None = None
    ) -> SafeResponse: ...


class RuntimeSettings(Protocol):
    async def limits(self, session: AsyncSession) -> KnowledgeLimits: ...

    async def retrieval(self, session: AsyncSession) -> RetrievalLimits: ...

    async def web_retention_days(self, session: AsyncSession) -> int: ...

    async def max_web_results(self, session: AsyncSession) -> int: ...


@dataclass(frozen=True, slots=True)
class RetrievedPassage:
    chunk_id: UUID
    source_id: UUID
    source_title: str
    source_uri: str | None
    heading: str | None
    text: str
    token_count: int
    flagged: bool


@dataclass(frozen=True, slots=True)
class RerankCandidate:
    chunk_id: UUID
    heading: str | None
    text: str


class Reranker(Protocol):
    async def __call__(self, query: str, candidates: Sequence[RerankCandidate]) -> Sequence[UUID]: ...
