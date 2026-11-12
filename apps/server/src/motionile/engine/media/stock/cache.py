import hashlib
import json
from typing import Final, Protocol

from pydantic import ValidationError

from motionile.engine.ai.storyboard_v3 import StockId, StockProviderName
from motionile.engine.media.stock.base import StockDownload, StockHit, StockPage, StockProvider, StockQuery
from motionile.engine.media.types import StockKind

CACHE_TTL_SECONDS: Final = 86_400
CACHE_VERSION: Final = "v1"
KEY_PREFIX: Final = "stock:cache"


class CacheStore(Protocol):
    async def get(self, key: str) -> bytes | None: ...

    async def set(self, key: str, value: bytes, ttl_seconds: int) -> None: ...


def search_key(provider: StockProviderName, query: StockQuery) -> str:
    fingerprint = json.dumps(
        [query.text, query.kind, query.orientation, query.min_width, query.min_height, query.page, query.per_page],
        separators=(",", ":"),
    )
    digest = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()
    return f"{KEY_PREFIX}:{CACHE_VERSION}:{provider}:search:{query.kind}:{digest}"


def lookup_key(provider: StockProviderName, kind: StockKind, stock_id: StockId) -> str:
    return f"{KEY_PREFIX}:{CACHE_VERSION}:{provider}:item:{kind}:{stock_id}"


class CachedStockProvider:
    def __init__(self, provider: StockProvider, store: CacheStore, *, ttl_seconds: int = CACHE_TTL_SECONDS) -> None:
        self._provider = provider
        self._store = store
        self._ttl = ttl_seconds

    @property
    def name(self) -> StockProviderName:
        return self._provider.name

    async def search(self, query: StockQuery) -> StockPage:
        key = search_key(self.name, query)
        cached = await self._store.get(key)
        if cached is not None:
            try:
                return StockPage.model_validate_json(cached)
            except ValidationError:
                pass
        page = await self._provider.search(query)
        await self._store.set(key, page.model_dump_json().encode("utf-8"), self._ttl)
        for hit in page.hits:
            item_key = lookup_key(self.name, hit.candidate.kind, hit.candidate.stock_id)
            await self._store.set(item_key, hit.model_dump_json().encode("utf-8"), self._ttl)
        return page

    async def lookup(self, kind: StockKind, stock_id: StockId) -> StockHit | None:
        key = lookup_key(self.name, kind, stock_id)
        cached = await self._store.get(key)
        if cached is not None:
            try:
                return StockHit.model_validate_json(cached)
            except ValidationError:
                pass
        hit = await self._provider.lookup(kind, stock_id)
        if hit is not None:
            await self._store.set(key, hit.model_dump_json().encode("utf-8"), self._ttl)
        return hit

    async def download(self, hit: StockHit, *, min_width: int) -> StockDownload:
        return await self._provider.download(hit, min_width=min_width)
