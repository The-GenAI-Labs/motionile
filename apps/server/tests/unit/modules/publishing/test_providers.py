import ipaddress
from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.publishing import EPOCH, NoHttp

from motionile.core.config import OutboundHttpSettings
from motionile.core.http.safe_client import (
    IPAddress,
    OutboundRequestBlockedError,
    ResponseTooLargeError,
    SafeHttpClient,
    SafeResponse,
)
from motionile.modules.publishing import Platform
from motionile.modules.publishing.providers import (
    AccountContext,
    AccountIdentity,
    AuthorizationRequest,
    ConnectRequest,
    ConnectResult,
    ErrorClass,
    ErrorClassification,
    ErrorRule,
    InvalidSiteUrlError,
    OAuthPublisherProvider,
    PostState,
    ProviderAlreadyRegisteredError,
    ProviderCallError,
    ProviderConfig,
    ProviderLimits,
    ProviderNotRegisteredError,
    ProviderRegistry,
    ProviderRejectedError,
    PublishRequest,
    PublishResult,
    Stage,
    StatusQuery,
    StatusResult,
    TokenSet,
    UploadHandle,
    ValidationResult,
    failure_from_response,
    normalize_site_url,
    parse_retry_after,
)
from motionile.modules.publishing.providers.fake import (
    FAKE_HOSTS,
    FakeProvider,
    FakeScript,
    fake_descriptor,
    register_fake_provider,
)

PUBLIC_ADDRESS = ipaddress.ip_address("93.184.216.34")
TARGET = UUID("01939a5e-0000-7000-8000-0000000000e1")


class NullSink:
    async def save(self, handle: UploadHandle) -> None:
        del handle


class MinimalProvider(OAuthPublisherProvider):
    descriptor = fake_descriptor(Platform.YOUTUBE)

    def authorization_url(self, request: AuthorizationRequest) -> str:
        return request.redirect_uri

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        del request
        return ConnectResult(())

    async def refresh(self, context: AccountContext) -> TokenSet:
        return context.tokens

    async def validate(self, context: AccountContext) -> ValidationResult:
        return ValidationResult(AccountIdentity(context.external_account_id))

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        del context, handle
        return PublishResult(str(request.target_id))

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        del context, query
        return StatusResult(PostState.NOT_FOUND)


def context() -> AccountContext:
    return AccountContext(
        account_id=TARGET,
        external_account_id="channel-1",
        tokens=TokenSet(access_token=SecretStr("token-value-0123456789")),
    )


def test_a_registry_builds_registered_providers_and_rejects_duplicates_and_unknown_platforms() -> None:
    registry = ProviderRegistry()
    script = FakeScript()
    register_fake_provider(registry, Platform.YOUTUBE, script)

    provider = registry.build(ProviderConfig(platform=Platform.YOUTUBE), NoHttp())

    assert isinstance(provider, FakeProvider)
    assert registry.has(Platform.YOUTUBE)
    assert not registry.has(Platform.X)
    assert registry.platforms() == frozenset({Platform.YOUTUBE})
    assert registry.descriptor(Platform.YOUTUBE).allowed_hosts == FAKE_HOSTS
    with pytest.raises(ProviderAlreadyRegisteredError):
        registry.add(fake_descriptor(Platform.YOUTUBE), lambda config, http: FakeProvider(config, http, script))
    with pytest.raises(ProviderNotRegisteredError):
        registry.build(ProviderConfig(platform=Platform.X), NoHttp())
    with pytest.raises(ProviderNotRegisteredError):
        registry.descriptor(Platform.X)


def test_the_registry_decorator_registers_a_provider_class_by_its_descriptor() -> None:
    registry = ProviderRegistry()

    @registry.register
    class OwnProvider(MinimalProvider):
        descriptor = fake_descriptor(Platform.DEVTO)

    provider = registry.build(ProviderConfig(platform=Platform.DEVTO), NoHttp())

    assert isinstance(provider, OwnProvider)
    assert registry.has(Platform.DEVTO)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, ErrorClass.VALIDATION),
        (401, ErrorClass.AUTH),
        (403, ErrorClass.REJECTED),
        (404, ErrorClass.REJECTED),
        (408, ErrorClass.TRANSIENT),
        (409, ErrorClass.REJECTED),
        (413, ErrorClass.VALIDATION),
        (422, ErrorClass.VALIDATION),
        (429, ErrorClass.RATE_LIMITED),
        (500, ErrorClass.TRANSIENT),
        (502, ErrorClass.TRANSIENT),
        (503, ErrorClass.TRANSIENT),
        (504, ErrorClass.TRANSIENT),
    ],
)
def test_http_statuses_are_classified_by_default(status: int, expected: ErrorClass) -> None:
    classified = ErrorClassification().classify(ProviderCallError("The platform said no.", status_code=status))

    assert classified.error_class is expected
    assert classified.code == f"platform_{expected.value}"
    assert classified.ambiguous is (expected is ErrorClass.TRANSIENT)


def test_a_rate_limit_carries_the_retry_time_or_a_default_wait() -> None:
    explicit = ErrorClassification().classify(
        ProviderCallError("slow down", status_code=429, retry_after=timedelta(seconds=90))
    )
    implicit = ErrorClassification().classify(ProviderCallError("slow down", status_code=429))

    assert explicit.retry_after == timedelta(seconds=90)
    assert implicit.retry_after == timedelta(minutes=15)


def test_platform_rules_override_the_status_table() -> None:
    rules = [
        ErrorRule(
            ErrorClass.RATE_LIMITED,
            "quota_exceeded",
            status_codes=frozenset({403}),
            platform_codes=frozenset({"quotaExceeded"}),
        ),
        ErrorRule(ErrorClass.AUTH, "token_revoked", platform_codes=frozenset({"invalid_grant"})),
    ]
    classification = ErrorClassification(rules)

    quota = classification.classify(ProviderCallError("quota", status_code=403, platform_code="quotaExceeded"))
    forbidden = classification.classify(ProviderCallError("no", status_code=403, platform_code="other"))
    revoked = classification.classify(ProviderCallError("gone", status_code=400, platform_code="invalid_grant"))

    assert (quota.error_class, quota.code) == (ErrorClass.RATE_LIMITED, "quota_exceeded")
    assert forbidden.error_class is ErrorClass.REJECTED
    assert (revoked.error_class, revoked.code) == (ErrorClass.AUTH, "token_revoked")


def test_timeouts_and_transport_errors_are_ambiguous_transient_failures() -> None:
    classification = ErrorClassification()

    for error in (httpx.ReadTimeout("slow"), TimeoutError(), httpx.ConnectError("refused"), ConnectionResetError()):
        classified = classification.classify(error)
        assert classified.error_class is ErrorClass.TRANSIENT
        assert classified.ambiguous


def test_blocked_requests_and_oversized_answers_are_rejections_and_unknown_errors_are_transient() -> None:
    classification = ErrorClassification()

    assert classification.classify(OutboundRequestBlockedError("private")).code == "outbound_blocked"
    assert classification.classify(ResponseTooLargeError(10)).code == "response_too_large"
    assert classification.classify(ProviderRejectedError("personal_account", "Use a professional account.")).code == (
        "personal_account"
    )
    unexpected = classification.classify(RuntimeError("secret-token-0123456789 leaked"))
    assert unexpected.error_class is ErrorClass.TRANSIENT
    assert "secret-token" not in unexpected.message


def test_platform_messages_are_collapsed_and_truncated() -> None:
    classified = ErrorClassification().classify(
        ProviderCallError("line one\n\n   line two " + "x" * 600, status_code=400)
    )

    assert "\n" not in classified.message
    assert len(classified.message) == 300


@pytest.mark.parametrize(("header", "expected"), [("120", timedelta(seconds=120)), ("Wed, 21 Oct", None), ("", None)])
def test_retry_after_headers_are_parsed_in_seconds_only(header: str, expected: timedelta | None) -> None:
    assert parse_retry_after({"retry-after": header}) == expected
    assert parse_retry_after({}) is None
    assert parse_retry_after({"retry-after": "99999999"}) == timedelta(hours=24)


def test_a_failure_is_built_from_a_response_with_its_retry_header() -> None:
    response = SafeResponse(429, httpx.Headers({"Retry-After": "30"}), b"", "https://api.example.com/x")

    failure = failure_from_response(response, platform_code="rate")

    assert (failure.status_code, failure.platform_code, failure.retry_after) == (429, "rate", timedelta(seconds=30))


def test_upload_handles_round_trip_through_the_target_state() -> None:
    handle = UploadHandle(state={"session": "abc", "parts": [1, 2]}, bytes_sent=2048, completed=False)

    restored = UploadHandle.from_state(handle.to_state())

    assert restored == handle
    assert UploadHandle.from_state({}) == UploadHandle()
    assert UploadHandle.from_state({"bytesSent": True, "completed": "yes"}) == UploadHandle()


async def test_the_fake_provider_follows_the_provider_contract_end_to_end() -> None:
    script = FakeScript(now=EPOCH)
    provider = FakeProvider(ProviderConfig(platform=Platform.YOUTUBE), NoHttp(), script)
    request = PublishRequest(target_id=TARGET)

    handle = await provider.prepare(context(), request)
    saved: list[UploadHandle] = []

    class Sink:
        async def save(self, handle: UploadHandle) -> None:
            saved.append(handle)

    uploaded = await provider.upload(context(), handle, request, Sink())
    result = await provider.publish(context(), uploaded, request)
    status = await provider.fetch_status(context(), StatusQuery(EPOCH, EPOCH + timedelta(hours=1)))

    assert saved == [uploaded]
    assert uploaded.completed
    assert result.external_post_id == f"fake-{TARGET}"
    assert status.state is PostState.NOT_FOUND
    assert script.calls == [Stage.PREPARE, Stage.UPLOAD, Stage.PUBLISH, Stage.FETCH_STATUS]


async def test_the_default_hooks_of_the_base_class_do_nothing_harmful() -> None:
    provider = MinimalProvider(ProviderConfig(platform=Platform.YOUTUBE), NoHttp())
    request = PublishRequest(target_id=TARGET)

    handle = await provider.prepare(context(), request)
    finished = await provider.upload(context(), handle, request, NullSink())

    assert handle == UploadHandle()
    assert finished.completed
    assert await provider.limits(context()) == ProviderLimits()
    assert await provider.revoke(context()) is None
    assert (
        provider.classify_error(ProviderCallError("x", status_code=401), Stage.PUBLISH).error_class is ErrorClass.AUTH
    )


def make_client(allowed: tuple[str, ...], dns: dict[str, str] | None = None) -> SafeHttpClient:
    table = dns or {}

    async def resolve(host: str, _port: int) -> list[IPAddress]:
        return [ipaddress.ip_address(table.get(host, str(PUBLIC_ADDRESS)))]

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    return SafeHttpClient(
        OutboundHttpSettings(), resolver=resolve, allowed_hosts=allowed, transport=httpx.MockTransport(handler)
    )


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://www.googleapis.com/upload", True),
        ("https://youtube.googleapis.com/x", True),
        ("https://upload.googleapis.com/x", True),
        ("https://googleapis.com/x", False),
        ("https://evilgoogleapis.com/x", False),
        ("https://www.googleapis.com.evil.example/x", False),
        ("https://api.linkedin.com/rest/posts", True),
        ("https://www.linkedin.com/x", False),
    ],
)
async def test_each_provider_is_limited_to_its_own_hosts_including_wildcard_suffixes(url: str, allowed: bool) -> None:
    client = make_client(("*.googleapis.com", "api.linkedin.com"))

    if allowed:
        assert (await client.get(url)).status_code == 200
    else:
        with pytest.raises(OutboundRequestBlockedError, match="not allowed for this client"):
            await client.get(url)


async def test_a_redirect_to_a_host_outside_the_allowlist_is_blocked() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == PUBLIC_ADDRESS.compressed or request.headers["host"] == "upload.googleapis.com":
            return httpx.Response(302, headers={"location": "https://attacker.example/steal"})
        return httpx.Response(200)

    async def resolve(_host: str, _port: int) -> list[IPAddress]:
        return [PUBLIC_ADDRESS]

    client = SafeHttpClient(
        OutboundHttpSettings(),
        resolver=resolve,
        allowed_hosts=("*.googleapis.com",),
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(OutboundRequestBlockedError, match=r"attacker\.example"):
        await client.get("https://upload.googleapis.com/resumable")


async def test_an_allowed_host_that_resolves_to_a_private_address_is_still_blocked() -> None:
    client = make_client(("*.googleapis.com",), {"upload.googleapis.com": "10.0.0.5"})

    with pytest.raises(OutboundRequestBlockedError, match="forbidden address"):
        await client.get("https://upload.googleapis.com/x")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://blog.example.com", "https://blog.example.com"),
        ("  https://Blog.Example.com/  ", "https://blog.example.com"),
        ("https://example.com/blog//wp/", "https://example.com/blog/wp"),
        ("https://example.com:443/blog", "https://example.com/blog"),
    ],
)
def test_site_urls_are_normalized(value: str, expected: str) -> None:
    assert normalize_site_url(value) == expected


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("", "site_url_length"),
        ("http://example.com", "site_url_not_https"),
        ("ftp://example.com", "site_url_not_https"),
        ("https://user:pass@example.com", "site_url_credentials"),
        ("https://example.com@evil.example", "site_url_credentials"),
        ("https://example.com?next=1", "site_url_query"),
        ("https://example.com/#frag", "site_url_query"),
        ("https://example.com:8443", "site_url_port"),
        ("https://127.0.0.1", "site_url_ip_literal"),
        ("https://[::1]", "site_url_ip_literal"),
        ("https://169.254.169.254", "site_url_ip_literal"),
        ("https://2130706433", "site_url_ip_literal"),
        ("https://localhost", "site_url_internal_host"),
        ("https://intranet", "site_url_internal_host"),
        ("https://service.internal", "site_url_internal_host"),
        ("https://printer.local", "site_url_internal_host"),
        ("https://example.com/a/../b", "site_url_path"),
        ("https://example.com/%2e%2e/b", "site_url_path"),
        ("https://exa mple.com", "site_url_host"),
        ("https://" + "a" * 300 + ".com", "site_url_length"),
    ],
)
def test_unsafe_site_urls_are_refused_with_a_stable_reason(value: str, reason: str) -> None:
    with pytest.raises(InvalidSiteUrlError) as raised:
        normalize_site_url(value)

    assert raised.value.reason == reason
