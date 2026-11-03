from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.graph_http import CLIENT_SECRET, NOW, REDIRECT_URI, GraphScript, SavedHandles, build

from motionile.core.http.safe_client import OutboundRequestBlockedError
from motionile.modules.publishing.providers import (
    AccountContext,
    AuthorizationRequest,
    ConnectRequest,
    ErrorClass,
    JsonValue,
    PostState,
    ProviderCallError,
    ProviderRejectedError,
    PublishRequest,
    Stage,
    StatusQuery,
    TokenSet,
    UploadHandle,
)
from motionile.modules.publishing.providers.base import MediaSource
from motionile.modules.publishing.providers.threads import ThreadsProvider

LONG_TOKEN = "TH" + "l" * 60
SHORT_TOKEN = "TH" + "s" * 60
TARGET = UUID("01939a5e-0000-7000-8000-0000000000f3")
SCOPES = ("threads_basic", "threads_content_publish")
API = "/v1.0"
SIGNED_URL = "https://cdn.motionile.test/media/u/1/post.mp4?sig=abc"
VIDEO = MediaSource(content_type="video/mp4", size_bytes=1_000, signed_url=SIGNED_URL)


def context(expires: bool = False) -> AccountContext:
    return AccountContext(
        account_id=TARGET,
        external_account_id="th-55",
        tokens=TokenSet(access_token=SecretStr(LONG_TOKEN), expires_at=NOW if expires else None),
        scopes=SCOPES,
    )


def post_request(
    *, settings: dict[str, JsonValue] | None = None, hashtags: tuple[str, ...] = ("physics", "ocean")
) -> PublishRequest:
    return PublishRequest(
        target_id=TARGET, caption=" How tides work ", hashtags=hashtags, video=VIDEO, settings=settings or {}
    )


def connect_request(code: str | None = "th-code#_") -> ConnectRequest:
    return ConnectRequest(scopes=SCOPES, code=code, redirect_uri=REDIRECT_URI)


def test_the_authorization_address_points_at_threads_with_the_threads_app() -> None:
    provider, _ = build(ThreadsProvider, GraphScript())

    url = httpx.URL(
        provider.authorization_url(AuthorizationRequest(state="s-1", redirect_uri=REDIRECT_URI, scopes=SCOPES))
    )

    assert (url.host, url.path) == ("threads.com", "/oauth/authorize")
    assert dict(url.params) == {
        "client_id": "app-id",
        "redirect_uri": REDIRECT_URI,
        "scope": "threads_basic,threads_content_publish",
        "response_type": "code",
        "state": "s-1",
    }


async def test_connecting_exchanges_the_code_for_a_long_lived_token_and_reads_the_profile() -> None:
    script = GraphScript()
    script.on("POST", "/oauth/access_token", {"access_token": SHORT_TOKEN, "user_id": 55, "token_type": "bearer"})
    script.on("GET", "/access_token", {"access_token": LONG_TOKEN, "token_type": "bearer", "expires_in": 5_183_944})
    script.on(
        "GET",
        f"{API}/me",
        {
            "id": "th-55",
            "username": "motionile",
            "name": "Motionile",
            "threads_profile_picture_url": "https://cdn.threads.example/a.jpg",
        },
    )
    provider, _ = build(ThreadsProvider, script)

    result = await provider.connect(connect_request())

    draft = result.accounts[0]
    assert draft.identity.external_id == "th-55"
    assert draft.identity.handle == "motionile"
    assert draft.identity.display_name == "Motionile"
    assert draft.identity.avatar_url == "https://cdn.threads.example/a.jpg"
    assert draft.identity.provider_user_id == "th-55"
    assert draft.tokens.access_token.get_secret_value() == LONG_TOKEN
    assert draft.tokens.expires_at == NOW + timedelta(seconds=5_183_944)
    assert draft.tokens.scopes == SCOPES
    exchange = script.calls("POST", "/oauth/access_token")[0]
    assert exchange.form == {
        "client_id": "app-id",
        "client_secret": CLIENT_SECRET.get_secret_value(),
        "code": "th-code",
        "grant_type": "authorization_code",
        "redirect_uri": REDIRECT_URI,
    }
    upgrade = script.calls("GET", "/access_token")[0]
    assert upgrade.query == {
        "grant_type": "th_exchange_token",
        "client_secret": CLIENT_SECRET.get_secret_value(),
        "access_token": SHORT_TOKEN,
    }
    profile_read = script.calls("GET", f"{API}/me")[0]
    assert profile_read.headers["authorization"] == f"Bearer {LONG_TOKEN}"
    assert "access_token" not in profile_read.query
    assert {item.host for item in script.requests} == {"graph.threads.com"}


async def test_a_missing_code_is_a_rejection_and_a_failed_exchange_is_a_validation_error() -> None:
    provider, _ = build(ThreadsProvider, GraphScript())
    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(connect_request(code=None))
    assert raised.value.code == "authorization_denied"

    script = GraphScript()
    script.on(
        "POST",
        "/oauth/access_token",
        {"error_type": "OAuthException", "code": 400, "error_message": "Invalid authorization code"},
        status=400,
    )
    failing, _ = build(ThreadsProvider, script)
    with pytest.raises(ProviderCallError) as failed:
        await failing.connect(connect_request())
    classified = failing.classify_error(failed.value, Stage.CONNECT)
    assert classified.error_class is ErrorClass.VALIDATION
    assert "Invalid authorization code" in classified.message


async def test_refreshing_swaps_in_a_new_sixty_day_token() -> None:
    script = GraphScript()
    script.on("GET", "/refresh_access_token", {"access_token": "TH" + "n" * 60, "expires_in": 5_184_000})
    provider, _ = build(ThreadsProvider, script)

    tokens = await provider.refresh(context(expires=True))

    assert tokens.access_token.get_secret_value() == "TH" + "n" * 60
    assert tokens.expires_at == NOW + timedelta(days=60)
    sent = script.calls("GET", "/refresh_access_token")[0]
    assert sent.query == {"grant_type": "th_refresh_token", "access_token": LONG_TOKEN}


async def test_an_expired_token_cannot_be_refreshed_and_is_an_auth_failure() -> None:
    script = GraphScript()
    script.on(
        "GET",
        "/refresh_access_token",
        {"error": {"message": "Session has expired", "type": "OAuthException", "code": 190, "error_subcode": 463}},
        status=400,
    )
    provider, _ = build(ThreadsProvider, script)

    with pytest.raises(ProviderCallError) as raised:
        await provider.refresh(context())

    classified = provider.classify_error(raised.value, Stage.REFRESH)
    assert (classified.error_class, classified.code) == (ErrorClass.AUTH, "token_expired")


async def test_validating_reads_the_profile_and_the_quota_is_read_live() -> None:
    script = GraphScript()
    script.on("GET", f"{API}/me", {"id": "th-55", "username": "motionile"})
    script.on(
        "GET", f"{API}/th-55/threads_publishing_limit", {"data": [{"quota_usage": 20, "config": {"quota_total": 250}}]}
    )
    provider, _ = build(ThreadsProvider, script)

    validated = await provider.validate(context())
    limits = await provider.limits(context())

    assert validated.identity.handle == "motionile"
    assert limits.remaining_posts == 230
    assert limits.details == {"quotaUsage": 20, "quotaTotal": 250, "quotaDurationSeconds": 86400}


async def test_preparing_creates_a_video_container_with_text_and_a_single_topic_tag() -> None:
    script = GraphScript()
    script.on("POST", f"{API}/th-55/threads", {"id": "container-1"})
    provider, _ = build(ThreadsProvider, script)

    handle = await provider.prepare(context(), post_request(settings={"is_made_with_ai": True}))

    assert handle.state == {"containerId": "container-1"}
    assert script.calls("POST", f"{API}/th-55/threads")[0].form == {
        "media_type": "VIDEO",
        "video_url": SIGNED_URL,
        "text": "How tides work",
        "topic_tag": "physics",
        "is_made_with_ai": "true",
        "access_token": LONG_TOKEN,
    }


@pytest.mark.parametrize(
    ("settings", "hashtags", "expected"),
    [
        ({"topic_tag": "#deep.sea&more"}, ("ignored",), "deepseamore"),
        ({}, ("#tides",), "tides"),
        ({}, (), None),
        ({}, ("." * 3,), None),
        ({}, ("x" * 51,), None),
    ],
)
async def test_the_topic_tag_follows_the_threads_rules(
    settings: dict[str, JsonValue], hashtags: tuple[str, ...], expected: str | None
) -> None:
    script = GraphScript()
    script.on("POST", f"{API}/th-55/threads", {"id": "container-1"})
    provider, _ = build(ThreadsProvider, script)

    await provider.prepare(context(), post_request(settings=settings, hashtags=hashtags))

    assert script.calls("POST", f"{API}/th-55/threads")[0].form.get("topic_tag") == expected


async def test_the_video_address_must_be_signed_https_ascii() -> None:
    provider, _ = build(ThreadsProvider, GraphScript())
    request = PublishRequest(
        target_id=TARGET, video=MediaSource(content_type="video/mp4", size_bytes=1, signed_url="http://cdn.test/a.mp4")
    )

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.prepare(context(), request)

    assert raised.value.code == "video_url_invalid"


def status_body(status: str, error: str | None = None) -> dict[str, object]:
    return {"id": "container-1", "status": status, **({"error_message": error} if error else {})}


async def test_the_container_poll_waits_before_each_read_and_checkpoints_the_state() -> None:
    script = GraphScript()
    script.sequence("GET", f"{API}/container-1", status_body("IN_PROGRESS"), status_body("FINISHED"))
    provider, pause = build(ThreadsProvider, script)
    sink = SavedHandles()

    finished = await provider.upload(
        context(), UploadHandle(state={"containerId": "container-1"}), post_request(), sink
    )

    assert pause.delays == [30.0, 30.0]
    assert finished.completed
    assert finished.state == {"containerId": "container-1", "containerStatus": "FINISHED", "polls": 2}
    assert script.calls("GET", f"{API}/container-1")[0].query["fields"] == "status,error_message"
    assert [item.state["containerStatus"] for item in sink.saved] == ["IN_PROGRESS", "FINISHED", "FINISHED"]


@pytest.mark.parametrize(
    ("error", "code", "error_class", "ambiguous"),
    [
        ("FAILED_DOWNLOADING_VIDEO", "media_fetch_failed", ErrorClass.TRANSIENT, False),
        ("FAILED_PROCESSING_VIDEO", "video_processing_failed", ErrorClass.VALIDATION, False),
        ("INVALID_ASPEC_RATIO", "aspect_ratio_invalid", ErrorClass.VALIDATION, False),
        ("INVALID_BIT_RATE", "bit_rate_invalid", ErrorClass.VALIDATION, False),
        ("INVALID_DURATION", "duration_invalid", ErrorClass.VALIDATION, False),
        ("INVALID_FRAME_RATE", "frame_rate_invalid", ErrorClass.VALIDATION, False),
        ("INVALID_AUDIO_CHANNELS", "audio_channels_invalid", ErrorClass.VALIDATION, False),
        ("INVALID_AUDIO_CHANNEL_LAYOUT", "audio_channels_invalid", ErrorClass.VALIDATION, False),
        ("UNKNOWN", "container_error", ErrorClass.TRANSIENT, False),
        (None, "container_error", ErrorClass.TRANSIENT, False),
    ],
)
async def test_container_errors_are_classified_from_the_error_message(
    error: str | None, code: str, error_class: ErrorClass, ambiguous: bool
) -> None:
    script = GraphScript()
    script.on("GET", f"{API}/container-1", status_body("ERROR", error))
    provider, _ = build(ThreadsProvider, script)
    sink = SavedHandles()

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(context(), UploadHandle(state={"containerId": "container-1"}), post_request(), sink)

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert (classified.error_class, classified.code, classified.ambiguous) == (error_class, code, ambiguous)
    assert sink.saved[-1].state["containerStatus"] == "ERROR"


async def test_an_expired_container_is_replaced_when_the_upload_is_retried() -> None:
    script = GraphScript()
    script.on("POST", f"{API}/th-55/threads", {"id": "container-new"})
    script.on("GET", f"{API}/container-new", status_body("FINISHED"))
    provider, _ = build(ThreadsProvider, script)
    expired = UploadHandle(state={"containerId": "container-old", "containerStatus": "EXPIRED"})

    finished = await provider.upload(context(), expired, post_request(), SavedHandles())

    assert finished.state["containerId"] == "container-new"
    assert script.calls("GET", f"{API}/container-old") == []


async def test_a_container_that_stays_in_progress_is_a_non_ambiguous_wait() -> None:
    script = GraphScript()
    script.on("GET", f"{API}/container-1", status_body("IN_PROGRESS"))
    provider, pause = build(ThreadsProvider, script)

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(
            context(), UploadHandle(state={"containerId": "container-1"}), post_request(), SavedHandles()
        )

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert (classified.code, classified.ambiguous) == ("media_not_ready", False)
    assert sum(pause.delays) == 300


async def test_publishing_posts_the_container_and_returns_the_permalink() -> None:
    script = GraphScript()
    script.on("POST", f"{API}/th-55/threads_publish", {"id": "post-9"})
    script.on("GET", f"{API}/post-9", {"id": "post-9", "permalink": "https://www.threads.com/@motionile/post/abc"})
    provider, _ = build(ThreadsProvider, script)

    result = await provider.publish(context(), UploadHandle(state={"containerId": "container-1"}), post_request())

    assert result.external_post_id == "post-9"
    assert result.external_url == "https://www.threads.com/@motionile/post/abc"
    assert script.calls("POST", f"{API}/th-55/threads_publish")[0].form == {
        "creation_id": "container-1",
        "access_token": LONG_TOKEN,
    }


async def test_publishing_without_a_container_is_rejected_and_a_permalink_failure_is_tolerated() -> None:
    provider, _ = build(ThreadsProvider, GraphScript())
    with pytest.raises(ProviderRejectedError) as raised:
        await provider.publish(context(), UploadHandle(), post_request())
    assert raised.value.code == "publish_state_missing"

    script = GraphScript()
    script.on("POST", f"{API}/th-55/threads_publish", {"id": "post-9"})
    script.on("GET", f"{API}/post-9", {"error": {"message": "x", "code": 2}}, status=503)
    tolerant, _ = build(ThreadsProvider, script)
    result = await tolerant.publish(context(), UploadHandle(state={"containerId": "container-1"}), post_request())
    assert (result.external_post_id, result.external_url) == ("post-9", None)


async def test_a_publish_timeout_is_ambiguous_and_made_exactly_once() -> None:
    script = GraphScript()
    script.fail("POST", f"{API}/th-55/threads_publish", httpx.ReadTimeout("slow"))
    provider, _ = build(ThreadsProvider, script)

    with pytest.raises(httpx.ReadTimeout) as raised:
        await provider.publish(context(), UploadHandle(state={"containerId": "container-1"}), post_request())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)
    assert len(script.calls("POST", f"{API}/th-55/threads_publish")) == 1


async def test_the_link_limit_error_is_a_validation_error_by_its_named_type() -> None:
    script = GraphScript()
    script.on(
        "POST",
        f"{API}/th-55/threads",
        {"error": {"message": "Too many links", "type": "THREADS_API__LINK_LIMIT_EXCEEDED", "code": 100}},
        status=400,
    )
    provider, _ = build(ThreadsProvider, script)

    with pytest.raises(ProviderCallError) as raised:
        await provider.prepare(context(), post_request())

    classified = provider.classify_error(raised.value, Stage.PREPARE)
    assert (classified.error_class, classified.code) == (ErrorClass.VALIDATION, "link_limit_exceeded")


def window_query(handle: UploadHandle | None = None, caption: str | None = "How tides work") -> StatusQuery:
    return StatusQuery(NOW - timedelta(minutes=5), NOW + timedelta(minutes=30), caption=caption, handle=handle)


def post_listing() -> dict[str, object]:
    return {
        "data": [
            {
                "id": "post-1",
                "text": "Other",
                "timestamp": "2026-11-02T12:04:00+0000",
                "permalink": "https://www.threads.example/post/1",
            },
            {
                "id": "post-2",
                "text": "How tides work",
                "timestamp": "2026-11-02T12:06:00+0000",
                "permalink": "https://www.threads.example/post/2",
            },
            {
                "id": "post-3",
                "text": "How tides work",
                "timestamp": "2026-11-02T08:06:00+0000",
                "permalink": "https://www.threads.example/post/3",
            },
        ]
    }


async def test_a_published_container_is_resolved_by_listing_posts_in_the_widened_date_window() -> None:
    script = GraphScript()
    script.on("GET", f"{API}/container-1", status_body("PUBLISHED"))
    script.on("GET", f"{API}/th-55/threads", post_listing())
    provider, _ = build(ThreadsProvider, script)

    result = await provider.fetch_status(context(), window_query(UploadHandle(state={"containerId": "container-1"})))

    assert result.state is PostState.PUBLISHED
    assert (result.external_post_id, result.external_url) == ("post-2", "https://www.threads.example/post/2")
    listing = script.calls("GET", f"{API}/th-55/threads")[0]
    assert (listing.query["since"], listing.query["until"]) == ("2026-11-01", "2026-11-03")


async def test_threads_without_a_visible_post_are_still_reported_as_published_when_the_container_says_so() -> None:
    script = GraphScript()
    script.on("GET", f"{API}/container-1", status_body("PUBLISHED"))
    script.on("GET", f"{API}/th-55/threads", {"data": []})
    provider, _ = build(ThreadsProvider, script)

    result = await provider.fetch_status(context(), window_query(UploadHandle(state={"containerId": "container-1"})))

    assert (result.state, result.detail) == (PostState.PUBLISHED, "media_id_unknown")


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("IN_PROGRESS", PostState.PROCESSING),
        ("FINISHED", PostState.NOT_FOUND),
        ("ERROR", PostState.FAILED),
        ("EXPIRED", PostState.FAILED),
    ],
)
async def test_unpublished_container_states_never_claim_a_publication(status: str, expected: PostState) -> None:
    script = GraphScript()
    script.on("GET", f"{API}/container-1", status_body(status))
    provider, _ = build(ThreadsProvider, script)

    result = await provider.fetch_status(context(), window_query(UploadHandle(state={"containerId": "container-1"})))

    assert result.state is expected


async def test_without_a_container_posts_are_matched_by_text_and_a_blank_caption_matches_nothing() -> None:
    script = GraphScript()
    script.on("GET", f"{API}/th-55/threads", post_listing())
    provider, _ = build(ThreadsProvider, script)

    assert (await provider.fetch_status(context(), window_query())).external_post_id == "post-2"
    assert (await provider.fetch_status(context(), window_query(caption="Other topic"))).state is PostState.NOT_FOUND
    assert (await provider.fetch_status(context(), window_query(caption=None))).state is PostState.NOT_FOUND


async def test_the_provider_can_only_reach_the_threads_hosts() -> None:
    provider, _ = build(ThreadsProvider, GraphScript())

    assert ThreadsProvider.descriptor.allowed_hosts == ("graph.threads.com", "graph.threads.net")
    for url in ("https://graph.facebook.com/me", "https://threads.com/oauth/authorize", "https://www.threads.com/x"):
        with pytest.raises(OutboundRequestBlockedError, match="not allowed for this client"):
            await provider.http.request("GET", url)
