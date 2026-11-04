from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.platforms import articles, google, linkedin, meta, tiktok, x
from tests.fakes.platforms.oauth import Credentials, challenge_of, parse_authorization
from tests.fakes.platforms.sites import GHOST_KEY, WORDPRESS_PASSWORD, WORDPRESS_USER
from tests.fakes.platforms.wire import WorkerKilledError, killing_worker, respond, timing_out
from tests.fakes.platforms.world import GHOST_HOST, WORDPRESS_HOST, PlatformWorld, callback_uri

from motionile.core.clock import FrozenClock
from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.oauth import new_pkce_pair
from motionile.modules.publishing.providers import (
    AccountContext,
    AuthorizationRequest,
    ClientCredentials,
    ConnectRequest,
    MediaSource,
    OAuthPublisherProvider,
    PostState,
    ProviderCallError,
    ProviderConfig,
    PublisherProvider,
    PublishRequest,
    StatusQuery,
    UploadHandle,
    provider_registry,
)
from motionile.modules.publishing.scopes import scopes_for

VIDEO_BYTES = 9_000_000
TITLE = "How does TCP work?"
CAPTION = "A short tour of the TCP handshake"
GROUP_CLIENTS = {
    Platform.YOUTUBE: (google.CLIENT_ID, google.CLIENT_SECRET),
    Platform.BLOGGER: (google.CLIENT_ID, google.CLIENT_SECRET),
    Platform.LINKEDIN: (linkedin.CLIENT_ID, linkedin.CLIENT_SECRET),
    Platform.INSTAGRAM: (meta.APP_ID, meta.APP_SECRET),
    Platform.FACEBOOK: (meta.APP_ID, meta.APP_SECRET),
    Platform.THREADS: (meta.THREADS_APP_ID, meta.THREADS_APP_SECRET),
    Platform.X: (x.CLIENT_ID, x.CLIENT_SECRET),
    Platform.TIKTOK: (tiktok.CLIENT_KEY, tiktok.CLIENT_SECRET),
}
KEY_CREDENTIALS = {
    Platform.DEVTO: {"api_key": articles.DEVTO_KEY},
    Platform.HASHNODE: {"api_key": articles.HASHNODE_TOKEN},
    Platform.WORDPRESS: {
        "site_url": f"https://{WORDPRESS_HOST}",
        "username": WORDPRESS_USER,
        "application_password": WORDPRESS_PASSWORD,
    },
    Platform.GHOST: {"site_url": f"https://{GHOST_HOST}", "admin_api_key": GHOST_KEY},
}
SETTINGS = {
    Platform.YOUTUBE: {"privacy_status": "private", "made_for_kids": False, "category_id": "27"},
    Platform.LINKEDIN: {"visibility": "PUBLIC"},
    Platform.TIKTOK: {
        "privacy_level": "SELF_ONLY",
        "disable_comment": False,
        "disable_duet": False,
        "disable_stitch": False,
        "brand_content_toggle": False,
        "brand_organic_toggle": False,
    },
}
ARTICLE = {"markdown": "## Handshake", "html": "<h2>Handshake</h2>", "summary": "A short tour of TCP"}
PULL_PLATFORMS = {Platform.INSTAGRAM, Platform.FACEBOOK, Platform.THREADS}


class PieceStream:
    def __init__(self, data: bytes) -> None:
        self.data = data

    async def open(self, offset: int = 0) -> AsyncIterator[bytes]:
        for start in range(offset, len(self.data), 1 << 20):
            yield self.data[start : start + (1 << 20)]


class Sink:
    async def save(self, handle: UploadHandle) -> None:
        del handle


async def skip(seconds: float) -> None:
    del seconds


def world_at_now() -> PlatformWorld:
    return PlatformWorld(FrozenClock(datetime.now(UTC)))


def provider_for(world: PlatformWorld, platform: Platform) -> PublisherProvider:
    descriptor = provider_registry.descriptor(platform)
    client = GROUP_CLIENTS.get(platform)
    config = ProviderConfig(
        platform=platform,
        client=ClientCredentials(client[0], SecretStr(client[1])) if client else None,
        redirect_uri=callback_uri(platform),
        api_version="v26.0" if platform in {Platform.INSTAGRAM, Platform.FACEBOOK} else None,
    )
    provider = provider_registry.build(config, world.internet.client(descriptor.allowed_hosts))
    for attribute in ("pause", "sleep"):
        if hasattr(provider, attribute):
            setattr(provider, attribute, skip)
    return provider


async def connect(world: PlatformWorld, platform: Platform, provider: PublisherProvider) -> AccountContext:
    if provider.descriptor.kind is ConnectionKind.API_KEY:
        request = ConnectRequest(
            credentials={name: SecretStr(value) for name, value in KEY_CREDENTIALS[platform].items()}
        )
    else:
        assert isinstance(provider, OAuthPublisherProvider)
        pair = new_pkce_pair()
        scopes = scopes_for(platform)
        pkce = provider.descriptor.uses_pkce
        url = provider.authorization_url(
            AuthorizationRequest(
                state="state-1",
                redirect_uri=callback_uri(platform),
                scopes=scopes,
                code_challenge=pair.challenge if pkce else None,
            )
        )
        consent = world.authorize(platform, url)
        request = ConnectRequest(
            scopes=scopes,
            code=consent.code,
            redirect_uri=callback_uri(platform),
            code_verifier=SecretStr(pair.verifier) if pkce else None,
        )
    draft = (await provider.connect(request)).accounts[0]
    return AccountContext(
        account_id=uuid4(),
        external_account_id=draft.identity.external_id,
        tokens=draft.tokens,
        account_type=draft.identity.account_type,
        handle=draft.identity.handle,
        scopes=draft.tokens.scopes,
        metadata=dict(draft.identity.metadata),
    )


def publish_request(world: PlatformWorld, platform: Platform) -> PublishRequest:
    video = None
    if platform.content_kind.value == "video":
        data = bytes(range(251)) * (VIDEO_BYTES // 251 + 1)
        signed = None
        if platform in PULL_PLATFORMS:
            world.cdn.put("video.mp4", data[:VIDEO_BYTES])
            signed = world.cdn.issue("video.mp4", timedelta(hours=1))
        video = MediaSource(
            "video/mp4",
            VIDEO_BYTES,
            stream=PieceStream(data[:VIDEO_BYTES]),
            signed_url=signed,
            duration_ms=60_000,
            width=1080,
            height=1920,
        )
    is_article = platform.content_kind.value == "article"
    return PublishRequest(
        target_id=uuid4(),
        title=TITLE if is_article or platform in {Platform.YOUTUBE, Platform.LINKEDIN} else None,
        caption=CAPTION,
        hashtags=("tcp",),
        video=video,
        thumbnail=MediaSource("image/jpeg", 4, stream=PieceStream(b"\xff\xd8\xff\x00")),
        subtitles=b"1\n",
        settings=dict(SETTINGS.get(platform, {"status": "published"} if is_article else {})),
        article=dict(ARTICLE) if is_article else None,
        embed_url="https://www.youtube.com/watch?v=abcdefghijk",
    )


@pytest.mark.parametrize("platform", list(Platform), ids=lambda platform: platform.value)
async def test_each_provider_publishes_through_its_fake_platform_and_can_find_the_post_again(
    platform: Platform,
) -> None:
    world = world_at_now()
    provider = provider_for(world, platform)
    context = await connect(world, platform, provider)
    request = publish_request(world, platform)
    await provider.validate(context)

    handle = await provider.prepare(context, request)
    handle = await provider.upload(context, handle, request, Sink())
    result = await provider.publish(context, handle, request)

    now = world.clock.now()
    start, end = now - timedelta(minutes=10), now + timedelta(minutes=1)
    by_id = await provider.fetch_status(
        context,
        StatusQuery(window_start=start, window_end=end, external_post_id=result.external_post_id, title=request.title),
    )
    by_search = await provider.fetch_status(
        context,
        StatusQuery(window_start=start, window_end=end, title=request.title, caption=request.caption, handle=handle),
    )
    expected = PostState.NOT_FOUND if platform is Platform.LINKEDIN else PostState.PUBLISHED
    assert result.external_post_id
    assert by_id.state is expected
    assert by_search.state is expected


async def test_a_fault_with_an_after_effect_creates_the_post_before_the_failure_reaches_the_caller() -> None:
    world = world_at_now()
    provider = provider_for(world, Platform.DEVTO)
    context = await connect(world, Platform.DEVTO, provider)
    world.devto.faults.inject(articles.OP_DEVTO_CREATE, timing_out(), after_effect=True)

    with pytest.raises(httpx.ReadTimeout):
        await provider.publish(context, UploadHandle(), publish_request(world, Platform.DEVTO))

    assert len(world.devto.articles) == 1
    assert world.devto.faults.remaining(articles.OP_DEVTO_CREATE) == 0


async def test_a_fault_without_an_after_effect_leaves_the_platform_untouched() -> None:
    world = world_at_now()
    provider = provider_for(world, Platform.DEVTO)
    context = await connect(world, Platform.DEVTO, provider)
    world.devto.faults.inject(articles.OP_DEVTO_CREATE, respond(503))

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(context, UploadHandle(), publish_request(world, Platform.DEVTO))

    assert raised.value.status_code == 503
    assert world.devto.articles == []


async def test_a_fault_waits_for_the_requested_number_of_calls_and_a_kill_surfaces_as_a_base_exception() -> None:
    world = world_at_now()
    world.google.faults.inject(google.OP_CHUNK, killing_worker(), after_effect=True, skip=1)
    provider = provider_for(world, Platform.YOUTUBE)
    context = await connect(world, Platform.YOUTUBE, provider)
    request = publish_request(world, Platform.YOUTUBE)
    handle = await provider.prepare(context, request)

    with pytest.raises(WorkerKilledError):
        await provider.upload(context, handle, request, Sink())

    session = next(iter(world.google.sessions.values()))
    assert [start for start, _ in session.chunks] == [0, 8 * 1024 * 1024]


async def test_a_host_nobody_mounted_is_never_reached() -> None:
    client = world_at_now().internet.client(None)

    with pytest.raises(AssertionError, match="unmounted host"):
        await client.request("GET", "https://unknown.example.org/")


def test_an_authorization_code_works_once_and_only_with_the_matching_pkce_verifier() -> None:
    credentials = Credentials(FrozenClock(datetime.now(UTC)), "probe")
    pair = new_pkce_pair()
    assert challenge_of(pair.verifier) == pair.challenge
    seen = parse_authorization(
        "https://accounts.google.com/o/oauth2/v2/auth?client_id=c&redirect_uri=https%3A%2F%2Fr&state=s"
        f"&scope=a+b&code_challenge={pair.challenge}&code_challenge_method=S256"
    )
    first = credentials.consent(seen, "user")
    second = credentials.consent(seen, "user")

    assert credentials.redeem(first.code, "c", "https://r", "wrong-verifier-wrong-verifier-wrong-verifier-1") is None
    assert credentials.redeem(first.code, "c", "https://r", pair.verifier) is None
    assert credentials.redeem(second.code, "c", "https://r", pair.verifier) is not None
    assert credentials.redeem(second.code, "c", "https://r", pair.verifier) is None
