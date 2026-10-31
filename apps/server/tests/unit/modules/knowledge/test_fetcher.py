import httpx
import pytest
from tests.fakes.knowledge import RecordingLimiter, ScriptedHttp
from tests.fakes.voices import FakeKeyValue

from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError, SafeResponse
from motionile.modules.knowledge.domain import FailureCode, IngestFailure
from motionile.modules.knowledge.fetcher import FetchLimits, PageFetcher
from motionile.modules.knowledge.robots import RobotsPolicy, agent_token

AGENT = "MotionileBot/1.0 (+https://motionile.com/bot)"
LIMITS = FetchLimits(timeout_seconds=5, max_bytes=1_000, per_minute=6)
PAGE = "https://example.com/article"
ROBOTS = "https://example.com/robots.txt"


def build() -> tuple[PageFetcher, ScriptedHttp, FakeKeyValue, RecordingLimiter]:
    http = ScriptedHttp()
    values = FakeKeyValue()
    limiter = RecordingLimiter()
    return PageFetcher(http, RobotsPolicy(http, values, AGENT), limiter, AGENT), http, values, limiter


async def failure_of(fetcher: PageFetcher, url: str = PAGE, limits: FetchLimits = LIMITS) -> FailureCode:
    with pytest.raises(IngestFailure) as raised:
        await fetcher.fetch(url, limits)
    return raised.value.code


def test_the_robots_token_is_the_product_name() -> None:
    assert agent_token(AGENT) == "MotionileBot"


async def test_a_page_is_fetched_with_the_identifying_user_agent_and_the_domain_limit() -> None:
    fetcher, http, _, limiter = build()
    http.respond(ROBOTS, b"User-agent: *\nAllow: /\n", content_type="text/plain")
    http.respond(PAGE, b"<html>hi</html>", content_type="text/html; charset=utf-8")

    page = await fetcher.fetch(PAGE, LIMITS)

    assert page.content == b"<html>hi</html>"
    assert page.content_type == "text/html"
    assert limiter.acquired == [("example.com", 6, 3)]
    assert {headers["User-Agent"] for _, headers in http.calls} == {AGENT}


async def test_an_explicit_disallow_stops_the_fetch_before_the_page_is_requested() -> None:
    fetcher, http, _, limiter = build()
    http.respond(ROBOTS, b"User-agent: MotionileBot\nDisallow: /article\n")
    http.respond(PAGE, b"secret")

    assert await failure_of(fetcher) == FailureCode.ROBOTS_DISALLOWED
    assert http.urls() == [ROBOTS]
    assert limiter.acquired == []


async def test_a_wildcard_disallow_applies_to_the_bot_too() -> None:
    fetcher, http, _, _ = build()
    http.respond(ROBOTS, b"User-agent: *\nDisallow: /\n")

    assert await failure_of(fetcher) == FailureCode.ROBOTS_DISALLOWED


async def test_robots_rules_are_cached_between_fetches() -> None:
    fetcher, http, values, _ = build()
    http.respond(ROBOTS, b"User-agent: *\nAllow: /\n")
    http.respond(PAGE, b"ok")

    await fetcher.fetch(PAGE, LIMITS)
    await fetcher.fetch(PAGE, LIMITS)

    assert http.urls().count(ROBOTS) == 1
    assert len(values.values) == 1


@pytest.mark.parametrize("status", [404, 410, 403])
async def test_a_missing_robots_file_allows_fetching(status: int) -> None:
    fetcher, http, _, _ = build()
    http.respond(ROBOTS, b"", status=status)
    http.respond(PAGE, b"ok")

    assert (await fetcher.fetch(PAGE, LIMITS)).content == b"ok"


@pytest.mark.parametrize(
    "outcome",
    [
        httpx.ConnectError("down"),
        OutboundRequestBlockedError("blocked"),
        ResponseTooLargeError(10),
        SafeResponse(503, httpx.Headers(), b"", ROBOTS),
    ],
)
async def test_unreachable_robots_fail_open_and_are_remembered_briefly(outcome: Exception | SafeResponse) -> None:
    fetcher, http, values, _ = build()
    http.routes[ROBOTS] = outcome
    http.respond(PAGE, b"ok")

    assert (await fetcher.fetch(PAGE, LIMITS)).content == b"ok"
    await fetcher.fetch(PAGE, LIMITS)

    assert http.urls().count(ROBOTS) == 1
    assert next(iter(values.ttls.values())).total_seconds() <= 120


async def test_a_busy_domain_fails_the_fetch_without_requesting_the_page() -> None:
    fetcher, http, _, limiter = build()
    limiter.failure = IngestFailure(FailureCode.DOMAIN_BUSY)
    http.respond(ROBOTS, b"")
    http.respond(PAGE, b"ok")

    assert await failure_of(fetcher) == FailureCode.DOMAIN_BUSY
    assert PAGE not in http.urls()


@pytest.mark.parametrize(
    ("outcome", "code"),
    [
        (OutboundRequestBlockedError("resolves to a forbidden address"), FailureCode.URL_BLOCKED),
        (ResponseTooLargeError(10), FailureCode.CONTENT_TOO_LARGE),
        (httpx.ReadError("reset"), FailureCode.FETCH_FAILED),
        (TimeoutError(), FailureCode.FETCH_TIMEOUT),
        (SafeResponse(401, httpx.Headers(), b"", PAGE), FailureCode.LOGIN_WALL),
        (SafeResponse(403, httpx.Headers(), b"", PAGE), FailureCode.LOGIN_WALL),
        (SafeResponse(404, httpx.Headers(), b"", PAGE), FailureCode.FETCH_FAILED),
        (SafeResponse(500, httpx.Headers(), b"", PAGE), FailureCode.FETCH_FAILED),
        (SafeResponse(200, httpx.Headers(), b"x" * 2_000, PAGE), FailureCode.CONTENT_TOO_LARGE),
    ],
)
async def test_every_fetch_problem_becomes_a_user_facing_failure_without_internals(
    outcome: Exception | SafeResponse, code: FailureCode
) -> None:
    fetcher, http, _, _ = build()
    http.respond(ROBOTS, b"")
    http.routes[PAGE] = outcome

    with pytest.raises(IngestFailure) as raised:
        await fetcher.fetch(PAGE, LIMITS)

    assert raised.value.code == code
    assert "forbidden" not in raised.value.message
    assert "reset" not in raised.value.message


async def test_a_redirect_to_another_host_is_checked_against_that_hosts_robots() -> None:
    fetcher, http, _, _ = build()
    http.respond(ROBOTS, b"")
    http.respond(PAGE, b"landed", final_url="https://other.example.org/page")
    http.respond("https://other.example.org/robots.txt", b"User-agent: *\nDisallow: /\n")

    assert await failure_of(fetcher) == FailureCode.ROBOTS_DISALLOWED


async def test_a_redirect_within_the_same_host_needs_no_second_robots_lookup() -> None:
    fetcher, http, _, _ = build()
    http.respond(ROBOTS, b"")
    http.respond(PAGE, b"landed", final_url="https://example.com/moved")

    page = await fetcher.fetch(PAGE, LIMITS)

    assert page.final_url == "https://example.com/moved"
    assert http.urls() == [ROBOTS, PAGE]


async def test_a_url_without_a_host_is_blocked() -> None:
    fetcher, _, _, _ = build()

    assert await failure_of(fetcher, "https:///nothing") == FailureCode.URL_BLOCKED
