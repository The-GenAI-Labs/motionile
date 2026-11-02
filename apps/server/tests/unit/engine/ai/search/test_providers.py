from datetime import UTC, datetime

import httpx
import pytest
from pydantic import SecretStr
from tests.unit.engine.ai.search.support import FakeSearchHttp, json_response, raw_response

from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError, SafeResponse
from motionile.engine.ai.search import (
    ExaProvider,
    SearchProvider,
    SearchRateLimited,
    SearchResult,
    SearchUnavailable,
    TavilyProvider,
)

KEY = SecretStr("tvly-secret-key")

TAVILY_PAYLOAD = {
    "query": "tides",
    "response_time": 0.8,
    "results": [
        {
            "title": "  Tides  explained ",
            "url": "https://oceanservice.noaa.gov/facts/tides.html",
            "content": "Tides are the rise and fall of sea levels.\n\tCaused by the Moon.",
            "score": 0.91,
            "published_date": "2025-03-04T10:00:00Z",
            "raw_content": None,
        },
        {"title": "No snippet", "url": "https://example.org/a", "published_date": "Mon, 01 Jan 2024 00:00:00 GMT"},
        {"title": "Bad scheme", "url": "javascript:alert(1)", "content": "x"},
        {"title": "Credentials", "url": "https://user:pw@example.org/", "content": "x"},
        {"title": "Whitespace", "url": "https://example.org/a b", "content": "x"},
        {"title": "Missing url", "content": "x"},
        "not an object",
        {"title": "Blocked", "url": "https://blocked.example.com/page", "content": "x"},
    ],
}

EXA_PAYLOAD = {
    "requestId": "abc",
    "results": [
        {
            "id": "1",
            "title": None,
            "url": "https://www.nasa.gov/tides",
            "publishedDate": "2025-06-01T00:00:00.000Z",
            "score": 0.5,
            "text": "Ocean tides are driven by gravity.",
            "author": "NASA",
        },
        {"id": "2", "title": "Second", "url": "https://example.org/b", "publishedDate": None, "score": None},
        {"id": "3", "title": "Broken", "url": 42},
    ],
}


async def test_tavily_sends_a_bearer_request_with_safe_defaults() -> None:
    http = FakeSearchHttp(json_response(TAVILY_PAYLOAD))
    provider = TavilyProvider(http, KEY, user_agent="MotionileBot/1.0 (+https://motionile.com/bot)")

    await provider.search("  tides   explained ", max_results=5, include_domains=["noaa.gov"], exclude_domains=["x.io"])

    request = http.requests[0]
    assert request.method == "POST"
    assert request.url == "https://api.tavily.com/search"
    assert request.headers["Authorization"] == "Bearer tvly-secret-key"
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["User-Agent"] == "MotionileBot/1.0 (+https://motionile.com/bot)"
    assert request.body == {
        "query": "tides explained",
        "max_results": 5,
        "search_depth": "basic",
        "topic": "general",
        "include_answer": False,
        "include_raw_content": False,
        "include_images": False,
        "include_domains": ["noaa.gov"],
        "exclude_domains": ["x.io"],
    }


async def test_tavily_omits_empty_domain_filters() -> None:
    http = FakeSearchHttp(json_response(TAVILY_PAYLOAD))

    await TavilyProvider(http, KEY).search("tides", max_results=3)

    assert "include_domains" not in http.requests[0].body
    assert "exclude_domains" not in http.requests[0].body
    assert "User-Agent" not in http.requests[0].headers


async def test_tavily_results_are_cleaned_and_invalid_items_dropped() -> None:
    http = FakeSearchHttp(json_response(TAVILY_PAYLOAD))

    results = await TavilyProvider(http, KEY).search("tides", max_results=10, exclude_domains=["blocked.example.com"])

    assert results == [
        SearchResult(
            title="Tides explained",
            url="https://oceanservice.noaa.gov/facts/tides.html",
            snippet="Tides are the rise and fall of sea levels. Caused by the Moon.",
            published_at=datetime(2025, 3, 4, 10, 0, tzinfo=UTC),
            score=0.91,
        ),
        SearchResult(
            title="No snippet",
            url="https://example.org/a",
            snippet="",
            published_at=datetime(2024, 1, 1, tzinfo=UTC),
            score=None,
        ),
    ]


async def test_tavily_truncates_to_max_results_and_filters_by_allowlist() -> None:
    http = FakeSearchHttp(json_response(TAVILY_PAYLOAD))

    assert len(await TavilyProvider(http, KEY).search("tides", max_results=1)) == 1
    only_noaa = await TavilyProvider(http, KEY).search("tides", max_results=10, include_domains=["noaa.gov"])
    assert [result.url for result in only_noaa] == ["https://oceanservice.noaa.gov/facts/tides.html"]


async def test_tavily_refuses_to_run_without_safe_search() -> None:
    http = FakeSearchHttp(json_response(TAVILY_PAYLOAD))

    with pytest.raises(ValueError, match="safe search"):
        await TavilyProvider(http, KEY).search("tides", max_results=3, safe_search=False)

    assert http.requests == []


async def test_exa_sends_camel_case_json_with_moderation() -> None:
    http = FakeSearchHttp(json_response(EXA_PAYLOAD))
    provider = ExaProvider(http, SecretStr("exa-secret"), base_url="https://exa.test/")

    await provider.search("tides", max_results=4, include_domains=["nasa.gov"], exclude_domains=["spam.io"])

    request = http.requests[0]
    assert request.url == "https://exa.test/search"
    assert request.headers["x-api-key"] == "exa-secret"
    assert "Authorization" not in request.headers
    assert request.body == {
        "query": "tides",
        "numResults": 4,
        "type": "auto",
        "moderation": True,
        "contents": {"text": {"maxCharacters": 800}},
        "includeDomains": ["nasa.gov"],
        "excludeDomains": ["spam.io"],
    }


async def test_exa_can_turn_moderation_off_only_when_asked() -> None:
    http = FakeSearchHttp(json_response(EXA_PAYLOAD))

    await ExaProvider(http, SecretStr("k")).search("tides", max_results=2, safe_search=False)

    assert http.requests[0].body["moderation"] is False


async def test_exa_results_are_mapped() -> None:
    http = FakeSearchHttp(json_response(EXA_PAYLOAD))

    results = await ExaProvider(http, SecretStr("k")).search("tides", max_results=10)

    assert results == [
        SearchResult(
            title="https://www.nasa.gov/tides",
            url="https://www.nasa.gov/tides",
            snippet="Ocean tides are driven by gravity.",
            published_at=datetime(2025, 6, 1, tzinfo=UTC),
            score=0.5,
        ),
        SearchResult(title="Second", url="https://example.org/b", snippet="", published_at=None, score=None),
    ]


@pytest.mark.parametrize("provider_type", [TavilyProvider, ExaProvider])
@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (json_response({}, status=401), "unauthorized"),
        (json_response({}, status=403), "unauthorized"),
        (json_response({}, status=432), "quota_exhausted"),
        (json_response({}, status=408), "timeout"),
        (json_response({}, status=504), "timeout"),
        (json_response({}, status=500), "server_error"),
        (json_response({}, status=503), "server_error"),
        (json_response({}, status=400), "rejected"),
        (raw_response(b"<html>not json</html>"), "invalid_response"),
        (json_response(["a", "list"]), "invalid_response"),
        (json_response({"results": "oops"}), "invalid_response"),
        (httpx.ReadTimeout("slow"), "timeout"),
        (httpx.ConnectError("down"), "unreachable"),
        (OutboundRequestBlockedError("private address"), "endpoint_blocked"),
        (ResponseTooLargeError(100), "response_too_large"),
    ],
)
async def test_failures_map_to_typed_errors(
    provider_type: type[TavilyProvider] | type[ExaProvider], response: SafeResponse | Exception, reason: str
) -> None:
    http = FakeSearchHttp(response)
    provider: SearchProvider = provider_type(http, SecretStr("k"))

    with pytest.raises(SearchUnavailable) as caught:
        await provider.search("tides", max_results=3)

    assert caught.value.reason == reason
    assert caught.value.code == "search_unavailable"


@pytest.mark.parametrize("provider_type", [TavilyProvider, ExaProvider])
async def test_rate_limits_carry_the_retry_after_hint(provider_type: type[TavilyProvider] | type[ExaProvider]) -> None:
    http = FakeSearchHttp(json_response({}, status=429, headers={"Retry-After": "12"}))

    with pytest.raises(SearchRateLimited) as caught:
        await provider_type(http, SecretStr("k")).search("tides", max_results=3)

    assert caught.value.retry_after_seconds == 12.0
    assert caught.value.code == "search_rate_limited"


async def test_rate_limits_without_a_usable_header() -> None:
    for header in ({}, {"Retry-After": "soon"}, {"Retry-After": "-5"}):
        http = FakeSearchHttp(json_response({}, status=429, headers=header))
        with pytest.raises(SearchRateLimited) as caught:
            await TavilyProvider(http, SecretStr("k")).search("tides", max_results=3)
        assert caught.value.retry_after_seconds is None


@pytest.mark.parametrize("provider_type", [TavilyProvider, ExaProvider])
@pytest.mark.parametrize(("query", "limit"), [("", 3), ("   ", 3), ("tides", 0), ("tides", 21)])
async def test_invalid_requests_never_reach_the_network(
    provider_type: type[TavilyProvider] | type[ExaProvider], query: str, limit: int
) -> None:
    http = FakeSearchHttp(json_response({"results": []}))

    with pytest.raises(ValueError, match=r"search query|max_results"):
        await provider_type(http, SecretStr("k")).search(query, max_results=limit)

    assert http.requests == []


async def test_long_queries_are_trimmed_to_the_provider_limit() -> None:
    http = FakeSearchHttp(json_response({"results": []}))

    await ExaProvider(http, SecretStr("k")).search("tide " * 200, max_results=3)

    assert len(str(http.requests[0].body["query"])) <= 400


def test_keys_never_appear_in_reprs_or_errors() -> None:
    provider = TavilyProvider(FakeSearchHttp(json_response({})), SecretStr("tvly-super-secret"))
    other = ExaProvider(FakeSearchHttp(json_response({})), SecretStr("exa-super-secret"))

    assert "super-secret" not in repr(provider)
    assert "super-secret" not in repr(other)
    assert provider.name == "tavily"
    assert other.name == "exa"
