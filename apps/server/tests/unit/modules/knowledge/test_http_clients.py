import httpx
import pytest
from tests.fakes.settings import make_settings

from motionile.core.config import AppEnv
from motionile.core.http.safe_client import OutboundRequestBlockedError, SafeHttpClient
from motionile.core.ratelimit.limiter import RateLimitDecision, RateLimitIdentity
from motionile.core.ratelimit.policies import RateLimitPolicy, RateLimitScope
from motionile.modules.knowledge.domain import FailureCode, IngestFailure
from motionile.modules.knowledge.fetch_client import FIXTURE_ORIGIN, LoopbackFixtureHttpClient, build_fetch_client
from motionile.modules.knowledge.fetcher import RedisDomainLimiter

FIXTURE = FIXTURE_ORIGIN
METADATA = "http://169.254.169.254/latest/meta-data/"


def redirecting(target: str) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": target})
        return httpx.Response(200, content=b"fixture", headers={"content-type": "text/plain"})

    return httpx.MockTransport(handler)


def fixture_client(transport: httpx.MockTransport) -> LoopbackFixtureHttpClient:
    return LoopbackFixtureHttpClient(make_settings(AppEnv.CI).outbound_http, transport=transport)


async def test_the_test_client_reaches_the_local_fixture_server_only() -> None:
    client = fixture_client(redirecting(FIXTURE + "/final"))
    try:
        response = await client.get(FIXTURE + "/page")
        assert response.content == b"fixture"
        followed = await client.get(FIXTURE + "/start")
        assert followed.url == FIXTURE + "/final"
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8766/page",
        "http://127.0.0.1:80/page",
        "http://127.0.0.1/page",
        "http://localhost:8765/page",
        "http://[::1]:8765/page",
        "http://127.0.0.2:8765/page",
        "https://127.0.0.1:8765/page",
        "http://127.0.0.1:8123/page",
    ],
)
async def test_the_test_client_refuses_every_loopback_origin_except_the_single_fixture_origin(url: str) -> None:
    client = fixture_client(redirecting(FIXTURE + "/final"))
    try:
        with pytest.raises(OutboundRequestBlockedError):
            await client.get(url)
    finally:
        await client.aclose()


async def test_the_fixture_origin_is_fixed_and_is_not_widened_by_earlier_requests() -> None:
    client = fixture_client(redirecting(FIXTURE + "/final"))
    try:
        await client.get(FIXTURE + "/page")
        with pytest.raises(OutboundRequestBlockedError):
            await client.get("http://127.0.0.1:9000/page")
        assert client.insecure_test_origins == frozenset({FIXTURE_ORIGIN})
    finally:
        await client.aclose()


@pytest.mark.parametrize(
    "target",
    [
        METADATA,
        "http://10.0.0.5/admin",
        "http://192.168.1.1/",
        "http://[fd00::1]/",
        "http://0.0.0.0/",
        "http://2130706433/",
        "file:///etc/passwd",
    ],
)
async def test_a_redirect_from_the_fixture_to_a_private_or_metadata_address_is_blocked(target: str) -> None:
    client = fixture_client(redirecting(target))
    try:
        with pytest.raises(OutboundRequestBlockedError):
            await client.get(FIXTURE + "/start")
    finally:
        await client.aclose()


@pytest.mark.parametrize("target", [METADATA, "http://10.0.0.5/", "http://[fd00::1]/"])
async def test_direct_requests_to_private_targets_are_blocked_even_in_test_mode(target: str) -> None:
    client = fixture_client(redirecting(target))
    try:
        with pytest.raises(OutboundRequestBlockedError):
            await client.get(target)
    finally:
        await client.aclose()


async def test_the_production_client_blocks_loopback_even_when_the_fixture_is_running() -> None:
    settings = make_settings(AppEnv.CI)
    client = build_fetch_client(settings)
    try:
        assert type(client) is SafeHttpClient
        for url in (FIXTURE + "/page", "http://localhost:8765/", "https://127.0.0.1/", METADATA):
            with pytest.raises(OutboundRequestBlockedError):
                await client.get(url)
    finally:
        await client.aclose()


async def test_the_test_switch_selects_the_fixture_client() -> None:
    settings = make_settings(AppEnv.CI)
    enabled = settings.model_copy(
        update={"knowledge": settings.knowledge.model_copy(update={"allow_private_fetch_for_tests": True})}
    )
    client = build_fetch_client(enabled)
    try:
        assert isinstance(client, LoopbackFixtureHttpClient)
    finally:
        await client.aclose()


async def test_the_client_reads_up_to_the_largest_configured_page_size() -> None:
    client = build_fetch_client(make_settings(AppEnv.CI))
    try:
        assert client.settings.max_response_bytes >= 52_428_800
    finally:
        await client.aclose()


class ScriptedChecker:
    def __init__(self, decisions: list[RateLimitDecision | None]) -> None:
        self.decisions = decisions
        self.seen: list[tuple[RateLimitPolicy, RateLimitIdentity]] = []

    async def check(self, policy: RateLimitPolicy, identity: RateLimitIdentity) -> RateLimitDecision | None:
        self.seen.append((policy, identity))
        return self.decisions.pop(0)


def denied(reset: int) -> RateLimitDecision:
    return RateLimitDecision(allowed=False, limit=6, remaining=0, reset_seconds=reset)


def allowed() -> RateLimitDecision:
    return RateLimitDecision(allowed=True, limit=6, remaining=3, reset_seconds=10)


async def test_the_domain_limiter_uses_a_per_domain_rule_with_the_configured_rate() -> None:
    checker = ScriptedChecker([allowed()])

    await RedisDomainLimiter(checker).acquire("example.com", per_minute=6, patience=3)

    [(policy, identity)] = checker.seen
    [rule] = policy.rules
    assert (rule.limit, rule.window_seconds, rule.scope) == (6, 60, RateLimitScope.IDENTIFIER)
    assert identity.identifier == "example.com"
    assert identity.user_id is None


async def test_the_domain_limiter_waits_for_the_window_and_retries() -> None:
    checker = ScriptedChecker([denied(7), denied(2), allowed()])
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    await RedisDomainLimiter(checker, sleep).acquire("example.com", per_minute=6, patience=3)

    assert slept == [7, 2]


async def test_the_domain_limiter_caps_each_wait_and_gives_up_as_busy() -> None:
    checker = ScriptedChecker([denied(55), denied(55), denied(55)])
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    with pytest.raises(IngestFailure) as raised:
        await RedisDomainLimiter(checker, sleep).acquire("example.com", per_minute=6, patience=2)

    assert raised.value.code == FailureCode.DOMAIN_BUSY
    assert slept == [20, 20]


async def test_with_no_patience_a_busy_domain_fails_without_sleeping() -> None:
    checker = ScriptedChecker([denied(30)])
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    with pytest.raises(IngestFailure):
        await RedisDomainLimiter(checker, sleep).acquire("example.com", per_minute=6, patience=0)

    assert slept == []


async def test_a_disabled_limiter_never_blocks() -> None:
    await RedisDomainLimiter(ScriptedChecker([None])).acquire("example.com", per_minute=1, patience=0)
