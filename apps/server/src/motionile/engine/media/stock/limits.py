import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final, Protocol

from motionile.engine.ai.storyboard_v3 import StockId, StockProviderName
from motionile.engine.media.stock.base import (
    StockDownload,
    StockHit,
    StockPage,
    StockProvider,
    StockQuery,
    StockRateLimitedError,
)
from motionile.engine.media.stock.pexels import PexelsQuota
from motionile.engine.media.types import StockKind

KEY_PREFIX: Final = "stock:quota"
SECONDS_PER_MINUTE: Final = 60
SECONDS_PER_HOUR: Final = 3_600
SECONDS_PER_MONTH: Final = 30 * 86_400

type Clock = Callable[[], float]
type QuotaReader = Callable[[], PexelsQuota | None]


@dataclass(frozen=True, slots=True)
class QuotaRule:
    limit: int
    window_seconds: int


PROVIDER_QUOTAS: Final[Mapping[StockProviderName, tuple[QuotaRule, ...]]] = {
    "pixabay": (QuotaRule(100, SECONDS_PER_MINUTE),),
    "pexels": (QuotaRule(200, SECONDS_PER_HOUR), QuotaRule(20_000, SECONDS_PER_MONTH)),
}
DEFAULT_COOLDOWN_SECONDS: Final[Mapping[StockProviderName, float]] = {
    "pixabay": float(SECONDS_PER_MINUTE),
    "pexels": float(SECONDS_PER_HOUR),
}


class QuotaStore(Protocol):
    async def take(self, key: str, limit: int, window_seconds: int) -> bool: ...

    async def block(self, key: str, seconds: float) -> None: ...

    async def blocked_for(self, key: str) -> float: ...


@dataclass
class InMemoryQuotaStore:
    clock: Clock = time.monotonic
    hits: dict[str, deque[float]] = field(default_factory=dict[str, deque[float]])
    blocked_until: dict[str, float] = field(default_factory=dict[str, float])

    async def take(self, key: str, limit: int, window_seconds: int) -> bool:
        now = self.clock()
        window = self.hits.setdefault(key, deque[float]())
        while window and window[0] <= now - window_seconds:
            window.popleft()
        if len(window) >= limit:
            return False
        window.append(now)
        return True

    async def block(self, key: str, seconds: float) -> None:
        until = self.clock() + max(seconds, 0.0)
        self.blocked_until[key] = max(self.blocked_until.get(key, 0.0), until)

    async def blocked_for(self, key: str) -> float:
        return max(self.blocked_until.get(key, 0.0) - self.clock(), 0.0)


def quota_key(provider: StockProviderName, suffix: str) -> str:
    return f"{KEY_PREFIX}:{provider}:{suffix}"


class LimitedStockProvider:
    def __init__(  # noqa: PLR0913
        self,
        provider: StockProvider,
        store: QuotaStore,
        *,
        rules: Sequence[QuotaRule] | None = None,
        cooldown_seconds: float | None = None,
        quota: QuotaReader | None = None,
        wall_clock: Clock = time.time,
    ) -> None:
        self._provider = provider
        self._store = store
        self._rules = tuple(rules if rules is not None else PROVIDER_QUOTAS[provider.name])
        self._cooldown = cooldown_seconds if cooldown_seconds is not None else DEFAULT_COOLDOWN_SECONDS[provider.name]
        self._quota = quota
        self._wall_clock = wall_clock

    @property
    def name(self) -> StockProviderName:
        return self._provider.name

    async def _admit(self) -> None:
        circuit = quota_key(self.name, "circuit")
        remaining = await self._store.blocked_for(circuit)
        if remaining > 0:
            raise StockRateLimitedError(remaining)
        for index, rule in enumerate(self._rules):
            if not await self._store.take(quota_key(self.name, str(index)), rule.limit, rule.window_seconds):
                raise StockRateLimitedError(float(rule.window_seconds))

    async def _observe(self) -> None:
        if self._quota is None:
            return
        snapshot = self._quota()
        if snapshot is not None and snapshot.remaining == 0:
            wait = snapshot.reset_epoch_seconds - self._wall_clock()
            await self._store.block(quota_key(self.name, "circuit"), max(wait, self._cooldown))

    async def _trip(self, error: StockRateLimitedError) -> None:
        wait = error.retry_after_seconds if error.retry_after_seconds is not None else self._cooldown
        await self._store.block(quota_key(self.name, "circuit"), wait)

    async def search(self, query: StockQuery) -> StockPage:
        await self._admit()
        try:
            page = await self._provider.search(query)
        except StockRateLimitedError as error:
            await self._trip(error)
            raise
        await self._observe()
        return page

    async def lookup(self, kind: StockKind, stock_id: StockId) -> StockHit | None:
        await self._admit()
        try:
            hit = await self._provider.lookup(kind, stock_id)
        except StockRateLimitedError as error:
            await self._trip(error)
            raise
        await self._observe()
        return hit

    async def download(self, hit: StockHit, *, min_width: int) -> StockDownload:
        return await self._provider.download(hit, min_width=min_width)
