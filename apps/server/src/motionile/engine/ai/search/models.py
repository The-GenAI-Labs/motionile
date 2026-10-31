import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Final, Protocol

import httpx

from motionile.core.http.safe_client import SafeResponse

MAX_QUERY_CHARACTERS: Final = 400
MAX_RESULTS_LIMIT: Final = 20
MAX_TITLE_CHARACTERS: Final = 300
MAX_SNIPPET_CHARACTERS: Final = 1_000
MAX_URL_CHARACTERS: Final = 2_048
CONTROL_CHARACTERS: Final = re.compile(r"[\x00-\x1f\x7f-\x9f]+")
UNSAFE_URL_CHARACTERS: Final = re.compile(r"[\s\\\x00-\x1f\x7f]")


@dataclass(frozen=True, slots=True)
class SearchResult:
    title: str
    url: str
    snippet: str
    published_at: datetime | None = None
    score: float | None = None


class SearchHttp(Protocol):
    async def request(
        self, method: str, url: str, *, headers: Mapping[str, str] | None = None, content: bytes | None = None
    ) -> SafeResponse: ...


class SearchProvider(Protocol):
    name: str

    async def search(
        self,
        query: str,
        *,
        max_results: int,
        safe_search: bool = True,
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
    ) -> list[SearchResult]: ...


def clean_line(value: str, limit: int) -> str:
    return " ".join(CONTROL_CHARACTERS.sub(" ", value).split())[:limit]


def usable_url(value: str) -> str | None:
    candidate = value.strip()
    if not candidate or len(candidate) > MAX_URL_CHARACTERS or UNSAFE_URL_CHARACTERS.search(candidate):
        return None
    try:
        parsed = httpx.URL(candidate)
    except httpx.InvalidURL:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.host or parsed.userinfo:
        return None
    return candidate


def parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def build_result(title: str, url: str, snippet: str, published_at: object, score: float | None) -> SearchResult | None:
    safe_url = usable_url(url)
    if safe_url is None:
        return None
    cleaned_title = clean_line(title, MAX_TITLE_CHARACTERS) or safe_url
    return SearchResult(
        title=cleaned_title,
        url=safe_url,
        snippet=clean_line(snippet, MAX_SNIPPET_CHARACTERS),
        published_at=parse_timestamp(published_at),
        score=score,
    )


def validate_request(query: str, max_results: int) -> str:
    cleaned = clean_line(query, MAX_QUERY_CHARACTERS)
    if not cleaned:
        raise ValueError("the search query is empty")
    if not 1 <= max_results <= MAX_RESULTS_LIMIT:
        raise ValueError("max_results is out of range")
    return cleaned
