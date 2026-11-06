import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Final, Protocol

import structlog

from motionile.engine.ai.llm.models import CallContext, LlmUsage
from motionile.engine.ai.storyboard_v3 import StockProviderName
from motionile.engine.media.stock.base import (
    ATTRIBUTION_LINKS,
    AttributionLink,
    StockError,
    StockHit,
    StockProvider,
    StockQuery,
    license_accepted,
)

logger = structlog.get_logger(__name__)

DEFAULT_ENOUGH_HITS: Final = 8
WORD: Final = re.compile(r"[^\W_]+", re.UNICODE)
STOP_WORDS: Final = frozenset(
    {"a", "an", "and", "the", "of", "in", "on", "with", "for", "to", "at", "by", "from", "or", "is", "are"}
)

type HitFilter = Callable[[StockHit], bool]


class StockUsageLedger(Protocol):
    async def record(self, context: CallContext, usage: LlmUsage) -> None: ...


@dataclass(frozen=True, slots=True)
class StockSearchResult:
    hits: tuple[StockHit, ...]
    searched: tuple[StockProviderName, ...]
    failed: tuple[StockProviderName, ...] = field(default=())

    @property
    def attribution_links(self) -> tuple[AttributionLink, ...]:
        return tuple(ATTRIBUTION_LINKS[name] for name in self.searched)


def words(text: str) -> frozenset[str]:
    return frozenset(word for word in WORD.findall(text.lower()) if word not in STOP_WORDS)


def relevance(hit: StockHit, query_words: frozenset[str]) -> int:
    return len(query_words & words(hit.description))


def rank_hits(hits: Sequence[StockHit], query: str) -> list[StockHit]:
    query_words = words(query)
    ordered = sorted(enumerate(hits), key=lambda item: (-relevance(item[1], query_words), item[0]))
    return [hit for _, hit in ordered]


def accept_all(hit: StockHit) -> bool:
    del hit
    return True


def search_usage(provider: StockProviderName, query: StockQuery) -> LlmUsage:
    return LlmUsage(
        provider=provider,
        model=f"{query.kind}-search",
        input_tokens=0,
        output_tokens=0,
        cached_input_tokens=0,
        cost_micros_usd=0,
    )


class StockCatalog:
    def __init__(
        self,
        providers: Sequence[StockProvider],
        *,
        usage: StockUsageLedger | None = None,
        enough_hits: int = DEFAULT_ENOUGH_HITS,
    ) -> None:
        names = [provider.name for provider in providers]
        if len(set(names)) != len(names):
            raise ValueError("stock providers must have unique names")
        self._providers = tuple(providers)
        self._usage = usage
        self._enough = enough_hits

    @property
    def configured(self) -> bool:
        return bool(self._providers)

    @property
    def names(self) -> tuple[StockProviderName, ...]:
        return tuple(provider.name for provider in self._providers)

    def provider(self, name: StockProviderName) -> StockProvider | None:
        return next((provider for provider in self._providers if provider.name == name), None)

    async def search(
        self, query: StockQuery, context: CallContext | None, *, accept: HitFilter = accept_all
    ) -> StockSearchResult:
        usable: list[StockHit] = []
        searched: list[StockProviderName] = []
        failed: list[StockProviderName] = []
        for provider in self._providers:
            if len(usable) >= self._enough:
                break
            try:
                page = await provider.search(query)
            except StockError as error:
                logger.warning("stock.search_failed", provider=provider.name, code=error.code)
                failed.append(provider.name)
                continue
            searched.append(provider.name)
            await self._record(provider.name, query, context)
            usable.extend(hit for hit in page.hits if license_accepted(hit.candidate) and accept(hit))
        return StockSearchResult(
            hits=tuple(rank_hits(usable, query.text)), searched=tuple(searched), failed=tuple(failed)
        )

    async def _record(self, provider: StockProviderName, query: StockQuery, context: CallContext | None) -> None:
        if self._usage is None or context is None:
            return
        keyed = replace(context, call_key=f"{context.call_key}:stock:{provider}:{query.kind}:{query.page}")
        await self._usage.record(keyed, search_usage(provider, query))
