from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from motionile.engine.ai.search.domains import filter_results
from motionile.engine.ai.search.models import SearchResult, validate_request

type Fallback = Callable[[str], Sequence[SearchResult]]


@dataclass(frozen=True, slots=True)
class SearchCall:
    query: str
    max_results: int
    safe_search: bool
    include_domains: tuple[str, ...]
    exclude_domains: tuple[str, ...]


def normalize_query(query: str) -> str:
    return " ".join(query.casefold().split())


class FakeSearchProvider:
    name = "fake"

    def __init__(self, fixtures: Mapping[str, Sequence[SearchResult]], *, fallback: Fallback | None = None) -> None:
        self._fixtures = {normalize_query(query): tuple(results) for query, results in fixtures.items()}
        self._fallback = fallback
        self.calls: list[SearchCall] = []

    async def search(
        self,
        query: str,
        *,
        max_results: int,
        safe_search: bool = True,
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
    ) -> list[SearchResult]:
        cleaned = validate_request(query, max_results)
        self.calls.append(SearchCall(cleaned, max_results, safe_search, tuple(include_domains), tuple(exclude_domains)))
        key = normalize_query(cleaned)
        if key in self._fixtures:
            results: Sequence[SearchResult] = self._fixtures[key]
        elif self._fallback is not None:
            results = self._fallback(cleaned)
        else:
            results = ()
        return filter_results(results, exclude_domains, include_domains)[:max_results]
