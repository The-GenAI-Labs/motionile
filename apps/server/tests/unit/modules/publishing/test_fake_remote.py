from collections.abc import AsyncIterator
from datetime import timedelta
from ipaddress import IPv4Address, IPv6Address, ip_address
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from pydantic import SecretStr
from tests.fakes.publishing import EPOCH, NoHttp, provider_config_for
from tests.fakes.settings import make_settings

from motionile.core.clock import FrozenClock
from motionile.core.http.safe_client import OutboundRequestBlockedError, Resolver, SafeHttpClient
from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.modules.publishing import (
    FailureKind,
    FailureScript,
    FakeWorld,
    IdentityScript,
    LimitsScript,
    Platform,
    PostState,
    Stage,
    StatusScript,
)
from motionile.modules.publishing.providers import (
    AccountContext,
    ConnectRequest,
    ErrorClass,
    ProviderCallError,
    ProviderRejectedError,
    PublisherProvider,
    PublishRequest,
    StatusQuery,
    TokenSet,
    UploadHandle,
    provider_registry,
)
from motionile.modules.publishing.providers.fake import FAKE_HOSTS
from motionile.modules.publishing.providers.fake_remote import fake_registry

ACCOUNT = UUID("01939a5e-0000-7000-8000-0000000000a1")
OTHER_ACCOUNT = UUID("01939a5e-0000-7000-8000-0000000000a2")
TARGET = UUID("01939a5e-0000-7000-8000-0000000000b1")


@pytest.fixture
async def world() -> AsyncIterator[FakeWorld]:
    redis = FakeRedis()
    yield FakeWorld(RedisStore(redis, RedisKeyBuilder("test")))
    await redis.aclose()


def context(account_id: UUID = ACCOUNT, external_id: str = "fake-youtube-1") -> AccountContext:
    return AccountContext(
        account_id=account_id,
        external_account_id=external_id,
        tokens=TokenSet(access_token=SecretStr("token"), refresh_token=SecretStr("refresh")),
    )


def provider_for(world: FakeWorld, platform: Platform) -> PublisherProvider:
    registry = fake_registry(provider_registry, world, FrozenClock(EPOCH))
    return registry.build(provider_config_for(platform, "default"), NoHttp())


def oauth_request(code: str = "alice") -> ConnectRequest:
    return ConnectRequest(code=code, scopes=("scope",))


def key_request(**credentials: str) -> ConnectRequest:
    return ConnectRequest(credentials={name: SecretStr(value) for name, value in credentials.items()})


async def test_a_failure_queued_for_one_account_is_taken_once_in_order(world: FakeWorld) -> None:
    first = FailureScript(kind=FailureKind.RATE_LIMITED, retry_after_seconds=30)
    second = FailureScript(kind=FailureKind.AUTH)
    await world.push_failures(Platform.YOUTUBE, ACCOUNT, Stage.PUBLISH, first, 1)
    await world.push_failures(Platform.YOUTUBE, ACCOUNT, Stage.PUBLISH, second, 1)

    taken = [await world.take_failure(Platform.YOUTUBE, ACCOUNT, Stage.PUBLISH) for _ in range(3)]

    assert taken == [first, second, None]


async def test_a_failure_for_another_account_or_stage_is_not_taken(world: FakeWorld) -> None:
    await world.push_failures(Platform.YOUTUBE, OTHER_ACCOUNT, Stage.PUBLISH, FailureScript(kind=FailureKind.AUTH), 1)
    await world.push_failures(Platform.YOUTUBE, ACCOUNT, Stage.UPLOAD, FailureScript(kind=FailureKind.AUTH), 1)

    assert await world.take_failure(Platform.YOUTUBE, ACCOUNT, Stage.PUBLISH) is None
    assert await world.take_failure(Platform.X, ACCOUNT, Stage.PUBLISH) is None


async def test_a_platform_wide_failure_applies_to_any_account_after_the_account_ones(world: FakeWorld) -> None:
    await world.push_failures(Platform.X, None, Stage.PUBLISH, FailureScript(kind=FailureKind.TRANSIENT), 2)
    await world.push_failures(Platform.X, ACCOUNT, Stage.PUBLISH, FailureScript(kind=FailureKind.AUTH), 1)

    kinds = [(await world.take_failure(Platform.X, ACCOUNT, Stage.PUBLISH)) for _ in range(3)]

    assert [item.kind for item in kinds if item is not None] == [
        FailureKind.AUTH,
        FailureKind.TRANSIENT,
        FailureKind.TRANSIENT,
    ]
    assert await world.pending_failures(Platform.X, None, Stage.PUBLISH) == 0


@pytest.mark.parametrize(
    ("kind", "status_code", "transport"),
    [
        (FailureKind.TRANSIENT, 503, False),
        (FailureKind.AUTH, 401, False),
        (FailureKind.RATE_LIMITED, 429, False),
        (FailureKind.VALIDATION, 422, False),
        (FailureKind.REJECTED, 403, False),
        (FailureKind.TIMEOUT, None, True),
    ],
)
def test_each_failure_kind_becomes_the_provider_error_the_engine_classifies(
    kind: FailureKind, status_code: int | None, transport: bool
) -> None:
    error = FailureScript(kind=kind, retry_after_seconds=45).error()

    assert isinstance(error, ProviderCallError)
    assert error.status_code == status_code
    assert error.transport is transport
    assert (error.retry_after == timedelta(seconds=45)) is (not transport)


@pytest.mark.parametrize(
    ("kind", "error_class", "ambiguous"),
    [
        (FailureKind.TRANSIENT, ErrorClass.TRANSIENT, True),
        (FailureKind.TIMEOUT, ErrorClass.TRANSIENT, True),
        (FailureKind.AUTH, ErrorClass.AUTH, False),
        (FailureKind.RATE_LIMITED, ErrorClass.RATE_LIMITED, False),
        (FailureKind.VALIDATION, ErrorClass.VALIDATION, False),
        (FailureKind.REJECTED, ErrorClass.REJECTED, False),
    ],
)
async def test_a_scripted_publish_failure_is_classified_by_the_provider(
    world: FakeWorld, kind: FailureKind, error_class: ErrorClass, ambiguous: bool
) -> None:
    provider = provider_for(world, Platform.YOUTUBE)
    await world.push_failures(Platform.YOUTUBE, ACCOUNT, Stage.PUBLISH, FailureScript(kind=kind), 1)

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(context(), UploadHandle(), PublishRequest(target_id=TARGET))

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (error_class, ambiguous)


async def test_publishing_without_a_scripted_failure_returns_a_live_link_and_records_the_request(
    world: FakeWorld,
) -> None:
    provider = provider_for(world, Platform.DEVTO)

    result = await provider.publish(
        context(external_id="fake-devto-1"),
        UploadHandle(),
        PublishRequest(target_id=TARGET, title="Hash maps", caption="Short", hashtags=("python",)),
    )

    assert result.external_url == f"https://fake-platform.example/{ACCOUNT}/fake-{TARGET}"
    [call] = await world.calls(Platform.DEVTO, ACCOUNT)
    assert (call.stage, call.failed, call.target_id) == (Stage.PUBLISH, False, TARGET)
    assert (call.title, call.caption, call.hashtags) == ("Hash maps", "Short", ["python"])


async def test_the_recorded_call_carries_the_text_of_the_article_it_received(world: FakeWorld) -> None:
    provider = provider_for(world, Platform.DEVTO)
    article = {"markdown": "Watch it at https://example.test/v", "html": "<p>Watch it</p>", "title": "T"}

    await provider.publish(
        context(external_id="fake-devto-1"),
        UploadHandle(),
        PublishRequest(target_id=TARGET, title="T", article=article),
    )

    [call] = await world.calls(Platform.DEVTO, ACCOUNT)
    assert call.has_article
    assert call.article_text == "Watch it at https://example.test/v <p>Watch it</p>"


async def test_the_recorded_article_carries_the_disclosure_line_a_real_provider_appends(world: FakeWorld) -> None:
    provider = provider_for(world, Platform.DEVTO)
    article = {"markdown": "Watch it", "html": "<p>Watch it</p>", "title": "T"}
    line = "This article was created with the help of AI."

    await provider.publish(
        context(external_id="fake-devto-1"),
        UploadHandle(),
        PublishRequest(target_id=TARGET, title="T", article=article, settings={"ai_disclosure_line": line}),
    )

    [call] = await world.calls(Platform.DEVTO, ACCOUNT)
    assert call.article_text == f"Watch it\n\n*{line}* <p>Watch it</p>\n<p><em>{line}</em></p>"


async def test_a_failed_call_is_recorded_as_failed(world: FakeWorld) -> None:
    provider = provider_for(world, Platform.X)
    await world.push_failures(Platform.X, ACCOUNT, Stage.PUBLISH, FailureScript(kind=FailureKind.TIMEOUT), 1)

    with pytest.raises(ProviderCallError):
        await provider.publish(context(), UploadHandle(), PublishRequest(target_id=TARGET))

    [call] = await world.calls(Platform.X, ACCOUNT)
    assert call.failed is True


async def test_the_scripted_status_answers_the_lookup_after_an_uncertain_outcome(world: FakeWorld) -> None:
    provider = provider_for(world, Platform.LINKEDIN)
    query = StatusQuery(window_start=EPOCH, window_end=EPOCH + timedelta(hours=1))

    assert (await provider.fetch_status(context(), query)).state is PostState.NOT_FOUND

    await world.put_status(
        Platform.LINKEDIN,
        ACCOUNT,
        StatusScript(state=PostState.PUBLISHED, external_post_id="urn:post:1", external_url="https://example.com/p/1"),
    )
    found = await provider.fetch_status(context(), query)

    assert (found.state, found.external_url) == (PostState.PUBLISHED, "https://example.com/p/1")
    assert (await provider.fetch_status(context(OTHER_ACCOUNT), query)).state is PostState.NOT_FOUND


async def test_scripted_limits_reach_the_engine(world: FakeWorld) -> None:
    provider = provider_for(world, Platform.TIKTOK)
    await world.put_limits(
        Platform.TIKTOK,
        ACCOUNT,
        LimitsScript(
            remaining_posts=0,
            privacy_options=["SELF_ONLY"],
            max_duration_ms=5_000,
            details={"creatorNickname": "Motionile"},
        ),
    )

    limits = await provider.limits(context())

    assert (limits.remaining_posts, limits.privacy_options, limits.max_duration_ms) == (0, ("SELF_ONLY",), 5_000)
    assert limits.details == {"creatorNickname": "Motionile"}
    assert (await provider.limits(context(OTHER_ACCOUNT))).remaining_posts is None


async def test_connecting_with_an_oauth_code_returns_one_stable_account_for_that_code(world: FakeWorld) -> None:
    provider = provider_for(world, Platform.YOUTUBE)

    first = await provider.connect(oauth_request("alice"))
    again = await provider.connect(oauth_request("alice"))
    other = await provider.connect(oauth_request("bob"))

    [account] = first.accounts
    assert account.identity.external_id == again.accounts[0].identity.external_id
    assert account.identity.external_id != other.accounts[0].identity.external_id
    assert account.tokens.access_token.get_secret_value() == "fake-access-alice"
    assert account.tokens.expires_at == EPOCH + timedelta(days=30)


async def test_scripted_identities_replace_the_default_account(world: FakeWorld) -> None:
    await world.put_identities(
        Platform.FACEBOOK,
        [IdentityScript(external_id="page-1", handle="@one"), IdentityScript(external_id="page-2", handle="@two")],
    )

    result = await provider_for(world, Platform.FACEBOOK).connect(oauth_request())

    assert [item.identity.external_id for item in result.accounts] == ["page-1", "page-2"]


async def test_a_denied_authorization_is_rejected(world: FakeWorld) -> None:
    with pytest.raises(ProviderRejectedError) as raised:
        await provider_for(world, Platform.X).connect(oauth_request("denied"))

    assert raised.value.code == "authorization_denied"


@pytest.mark.parametrize("platform", [Platform.DEVTO, Platform.HASHNODE])
async def test_an_api_key_platform_connects_with_its_key_and_rejects_the_invalid_key(
    world: FakeWorld, platform: Platform
) -> None:
    provider = provider_for(world, platform)
    field = provider.descriptor.credential_fields[0].name

    connected = await provider.connect(key_request(**{field: "secret-key-1"}))

    assert connected.accounts[0].tokens.access_token.get_secret_value() == "fake-access-secret-key-1"
    with pytest.raises(ProviderRejectedError):
        await provider.connect(key_request(**{field: "invalid"}))


async def test_a_wordpress_connection_uses_the_secret_field_and_keeps_the_site_in_the_identity(
    world: FakeWorld,
) -> None:
    provider = provider_for(world, Platform.WORDPRESS)
    names = [item.name for item in provider.descriptor.credential_fields]
    site, username, secret = names[0], names[1], names[2]

    first = await provider.connect(key_request(**{site: "https://blog.example.com", username: "ana", secret: "pw one"}))
    second = await provider.connect(
        key_request(**{site: "https://other.example.com", username: "ana", secret: "pw one"})
    )

    assert first.accounts[0].identity.external_id != second.accounts[0].identity.external_id
    assert first.accounts[0].tokens.access_token.get_secret_value() == "fake-access-pw one"


@pytest.mark.parametrize(
    ("site", "code"),
    [
        ("http://blog.example.com", "site_url_not_https"),
        ("https://127.0.0.1", "site_url_ip_literal"),
        ("https://169.254.169.254/latest", "site_url_ip_literal"),
        ("https://user:pw@blog.example.com", "site_url_credentials"),
        ("https://blog.example.com:8443", "site_url_port"),
        ("https://intranet.corp", "site_url_internal_host"),
        ("https://localhost", "site_url_internal_host"),
        ("https://blog.example.com/?next=http://10.0.0.1", "site_url_query"),
    ],
)
@pytest.mark.parametrize("platform", [Platform.WORDPRESS, Platform.GHOST])
async def test_a_hostile_site_address_is_refused_before_the_fake_connects(
    world: FakeWorld, platform: Platform, site: str, code: str
) -> None:
    provider = provider_for(world, platform)
    names = [item.name for item in provider.descriptor.credential_fields]
    credentials = dict.fromkeys(names, "value")
    credentials["site_url"] = site

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(key_request(**credentials))

    assert raised.value.code == code
    assert await world.calls(platform, None) == []


async def test_the_fake_registry_serves_every_platform_with_the_real_descriptor_shape(world: FakeWorld) -> None:
    registry = fake_registry(provider_registry, world, FrozenClock(EPOCH))

    assert registry.platforms() == frozenset(Platform)
    for platform in Platform:
        faked = registry.descriptor(platform)
        real = provider_registry.descriptor(platform)
        assert faked.kind is real.kind is platform.kind
        assert faked.variants == real.variants
        assert faked.credential_fields == real.credential_fields
        assert faked.selects_account is real.selects_account
        assert faked.allowed_hosts in (FAKE_HOSTS, None)
        assert (faked.allowed_hosts is None) is (real.allowed_hosts is None)


async def test_connect_failures_are_scripted_per_platform_and_recorded_without_an_account(world: FakeWorld) -> None:
    provider = provider_for(world, Platform.THREADS)
    await world.push_failures(Platform.THREADS, None, Stage.CONNECT, FailureScript(kind=FailureKind.TRANSIENT), 1)

    with pytest.raises(ProviderCallError):
        await provider.connect(oauth_request())

    [call] = await world.calls(Platform.THREADS, None)
    assert (call.stage, call.failed, call.account_id) == (Stage.CONNECT, True, None)


def resolving_to(*addresses: str):
    async def resolver(host: str, port: int) -> list[IPv4Address | IPv6Address]:
        del host, port
        return [ip_address(address) for address in addresses]

    return resolver


async def unresolvable(host: str, port: int) -> list[IPv4Address | IPv6Address]:
    del port
    raise OutboundRequestBlockedError(f"could not resolve {host}")


def provider_with_resolver(world: FakeWorld, platform: Platform, resolver: Resolver) -> PublisherProvider:
    registry = fake_registry(provider_registry, world, FrozenClock(EPOCH))
    client = SafeHttpClient(make_settings().outbound_http, resolver=resolver)
    return registry.build(provider_config_for(platform, "default"), client)


@pytest.mark.parametrize("address", ["169.254.169.254", "10.0.0.5", "127.0.0.1", "192.168.1.9", "::1", "fd00::1"])
@pytest.mark.parametrize("platform", [Platform.WORDPRESS, Platform.GHOST])
async def test_a_site_that_resolves_to_a_private_address_is_blocked_before_the_fake_connects(
    world: FakeWorld, platform: Platform, address: str
) -> None:
    provider = provider_with_resolver(world, platform, resolving_to("93.184.216.34", address))
    credentials = {item.name: "value" for item in provider.descriptor.credential_fields}
    credentials["site_url"] = "https://blog.example.com"

    with pytest.raises(OutboundRequestBlockedError):
        await provider.connect(key_request(**credentials))

    assert await world.calls(platform, None) == []


@pytest.mark.parametrize("resolver", [resolving_to("93.184.216.34"), unresolvable])
async def test_a_public_or_unresolvable_site_connects_so_the_stack_needs_no_network(
    world: FakeWorld, resolver: Resolver
) -> None:
    provider = provider_with_resolver(world, Platform.WORDPRESS, resolver)
    credentials = {item.name: "value" for item in provider.descriptor.credential_fields}
    credentials["site_url"] = "https://blog.example.com"

    result = await provider.connect(key_request(**credentials))

    assert len(result.accounts) == 1
