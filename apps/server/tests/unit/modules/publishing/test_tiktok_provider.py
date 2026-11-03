from dataclasses import replace
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.social_http import (
    ACCESS_VALUE,
    CLIENT_VALUE,
    NOW,
    REDIRECT_URI,
    REFRESH_VALUE,
    TARGET_ID,
    FakeHttp,
    MemoryStream,
    RecordedRequest,
    RecordingSink,
    Sleeps,
    config_for_tests,
    context_for_tests,
    empty_reply,
    fixed_clock,
    json_reply,
)

from motionile.core.http.safe_client import OutboundRequestBlockedError
from motionile.modules.publishing import Platform
from motionile.modules.publishing.providers import (
    AccountContext,
    AuthorizationRequest,
    ConnectRequest,
    ErrorClass,
    JsonValue,
    MediaSource,
    PostState,
    ProviderCallError,
    ProviderRejectedError,
    PublishRequest,
    Stage,
    StatusQuery,
    UploadHandle,
    provider_registry,
)
from motionile.modules.publishing.providers.tiktok import TikTokProvider, plan_chunks

API = "https://open.tiktokapis.com/v2"
UPLOAD_HOST = "https://open-upload.tiktokapis.com"
UPLOAD_URL = f"{UPLOAD_HOST}/upload/?upload_id=1&upload_token=2"
OPEN_ID = "open-id-0001"
SCOPES = ("user.info.basic", "video.publish")
CHUNK = 4_000
VIDEO_BYTES = bytes((index * 11) % 251 for index in range(10_000))
PUBLISH_ID = "v_pub_file~v2-1.7000000000000000001"
HOSTS = ("open.tiktokapis.com", "open-upload.tiktokapis.com")


def build(fake: FakeHttp, *, audited: bool = True) -> tuple[TikTokProvider, Sleeps]:
    provider = TikTokProvider(config_for_tests(Platform.TIKTOK, audited=audited), fake.client(HOSTS))
    provider.clock = fixed_clock()
    provider.chunk_bytes = CHUNK
    sleeps = Sleeps()
    provider.sleep = sleeps
    return provider, sleeps


def account(**overrides: Any) -> AccountContext:
    values: dict[str, Any] = {
        "account_type": "creator",
        "handle": "motionile",
        "scopes": SCOPES,
        "refresh_value": REFRESH_VALUE,
    }
    values.update(overrides)
    context = context_for_tests(OPEN_ID, **values)
    return replace(context, tokens=replace(context.tokens, extra={"open_id": OPEN_ID}))


def ok(data: dict[str, Any]) -> httpx.Response:
    return json_reply(200, {"data": data, "error": {"code": "ok", "message": "", "log_id": "log-1"}})


def failure(status: int, code: str, message: str = "failed") -> httpx.Response:
    return json_reply(status, {"data": {}, "error": {"code": code, "message": message, "log_id": "log-2"}})


def creator_info(**overrides: Any) -> httpx.Response:
    data: dict[str, Any] = {
        "creator_avatar_url": "https://p16.tiktokcdn.com/a.jpg",
        "creator_username": "motionile",
        "creator_nickname": "Motionile",
        "privacy_level_options": ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"],
        "comment_disabled": False,
        "duet_disabled": False,
        "stitch_disabled": True,
        "max_video_post_duration_sec": 300,
    }
    data.update(overrides)
    return ok(data)


def init_reply(publish_id: str = PUBLISH_ID, upload_url: str | None = UPLOAD_URL) -> httpx.Response:
    data: dict[str, Any] = {"publish_id": publish_id}
    if upload_url is not None:
        data["upload_url"] = upload_url
    return ok(data)


def status_reply(status: str, **extra: Any) -> httpx.Response:
    return ok({"status": status, **extra})


def settings(**overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "privacy_level": "PUBLIC_TO_EVERYONE",
        "disable_comment": False,
        "disable_duet": False,
        "disable_stitch": False,
        "brand_content_toggle": False,
        "brand_organic_toggle": False,
    }
    values.update(overrides)
    return values


def video(stream: MemoryStream | None = None, **overrides: Any) -> MediaSource:
    values: dict[str, Any] = {
        "content_type": "video/mp4",
        "size_bytes": len(VIDEO_BYTES),
        "stream": stream or MemoryStream(VIDEO_BYTES),
        "duration_ms": 45_000,
        "width": 720,
        "height": 1280,
    }
    values.update(overrides)
    return MediaSource(**values)


def request_for(**overrides: Any) -> PublishRequest:
    values: dict[str, Any] = {
        "target_id": TARGET_ID,
        "caption": "How a rainbow forms",
        "hashtags": ("physics", "#optics!"),
        "video": video(),
        "settings": settings(),
    }
    values.update(overrides)
    return PublishRequest(**values)


def script_publish(fake: FakeHttp, *statuses: httpx.Response) -> None:
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    fake.on("POST", f"{API}/post/publish/video/init/", init_reply())
    fake.on("PUT", UPLOAD_HOST, empty_reply(206))
    fake.on("POST", f"{API}/post/publish/status/fetch/", *(statuses or (status_reply("PUBLISH_COMPLETE"),)))


def test_the_provider_registers_with_both_api_hosts_and_no_pkce_for_the_web_flow() -> None:
    descriptor = provider_registry.descriptor(Platform.TIKTOK)

    assert descriptor.allowed_hosts == HOSTS
    assert not descriptor.uses_pkce
    assert descriptor.revocable


def test_the_authorization_url_lists_scopes_with_commas_and_the_client_key() -> None:
    provider, _ = build(FakeHttp())

    url = provider.authorization_url(AuthorizationRequest(state="state-1", redirect_uri=REDIRECT_URI, scopes=SCOPES))

    parts = urlsplit(url)
    query = parse_qs(parts.query)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://www.tiktok.com/v2/auth/authorize/"
    assert query["client_key"] == ["client-id-1"]
    assert query["scope"] == ["user.info.basic,video.publish"]
    assert query["state"] == ["state-1"]
    assert query["response_type"] == ["code"]
    assert "code_challenge" not in query


def test_a_pkce_challenge_is_forwarded_when_the_flow_supplies_one() -> None:
    provider, _ = build(FakeHttp())

    url = provider.authorization_url(
        AuthorizationRequest(state="s", redirect_uri=REDIRECT_URI, scopes=SCOPES, code_challenge="c-1")
    )

    query = parse_qs(urlsplit(url).query)
    assert query["code_challenge"] == ["c-1"]
    assert query["code_challenge_method"] == ["S256"]


def token_reply(**overrides: Any) -> httpx.Response:
    body: dict[str, Any] = {
        "access_token": ACCESS_VALUE,
        "expires_in": 86_400,
        "open_id": OPEN_ID,
        "refresh_expires_in": 31_536_000,
        "refresh_token": REFRESH_VALUE,
        "scope": "user.info.basic,video.publish",
        "token_type": "Bearer",
    }
    body.update(overrides)
    return json_reply(200, body)


async def test_connecting_exchanges_the_code_and_takes_the_identity_from_creator_info() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth/token/", token_reply())
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    provider, _ = build(fake)

    result = await provider.connect(ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI))

    (draft,) = result.accounts
    identity = draft.identity
    assert (identity.external_id, identity.handle, identity.display_name) == (OPEN_ID, "motionile", "Motionile")
    assert identity.avatar_url == "https://p16.tiktokcdn.com/a.jpg"
    assert draft.tokens.scopes == SCOPES
    assert draft.tokens.expires_at == NOW + timedelta(hours=24)
    assert draft.tokens.extra["open_id"] == OPEN_ID
    assert draft.tokens.extra["refresh_expires_at"] == (NOW + timedelta(days=365)).isoformat()
    exchange = fake.calls("POST", f"{API}/oauth/token/")[0]
    assert exchange.headers["cache-control"] == "no-cache"
    assert exchange.form == {
        "client_key": "client-id-1",
        "client_secret": CLIENT_VALUE,
        "code": "code-1",
        "grant_type": "authorization_code",
        "redirect_uri": REDIRECT_URI,
    }
    assert fake.calls("POST", f"{API}/post/publish/creator_info/query/")[0].headers["authorization"] == (
        f"Bearer {ACCESS_VALUE}"
    )


async def test_the_identity_falls_back_to_the_profile_when_creator_info_is_unavailable() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth/token/", token_reply())
    fake.on("POST", f"{API}/post/publish/creator_info/query/", failure(200, "spam_risk_too_many_posts"))
    fake.on(
        "GET",
        f"{API}/user/info/",
        ok({"user": {"open_id": OPEN_ID, "display_name": "Mo", "avatar_url": "https://p16.tiktokcdn.com/b.jpg"}}),
    )
    provider, _ = build(fake)

    result = await provider.connect(ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI))

    identity = result.accounts[0].identity
    assert (identity.display_name, identity.handle) == ("Mo", None)
    assert fake.calls("GET", f"{API}/user/info/")[0].query == {"fields": "open_id,avatar_url,display_name"}


async def test_an_invalid_token_during_identity_is_not_hidden_by_the_fallback() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth/token/", token_reply())
    fake.on("POST", f"{API}/post/publish/creator_info/query/", failure(401, "access_token_invalid"))
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.connect(ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI))

    assert provider.classify_error(raised.value, Stage.CONNECT).error_class is ErrorClass.AUTH


async def test_a_pkce_verifier_is_sent_when_the_flow_provides_one() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth/token/", token_reply())
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    provider, _ = build(fake)

    await provider.connect(
        ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI, code_verifier=SecretStr("verifier-1"))
    )

    assert fake.requests[0].form["code_verifier"] == "verifier-1"


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"scope": "user.info.basic"}, "tiktok_scopes_missing"),
        ({"open_id": None}, "tiktok_identity_missing"),
    ],
)
async def test_connections_missing_the_publish_scope_or_an_identity_are_rejected(
    overrides: dict[str, Any], code: str
) -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth/token/", token_reply(**overrides))
    provider, _ = build(fake)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI))

    assert raised.value.code == code


async def test_an_error_inside_a_successful_token_answer_is_a_failure() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{API}/oauth/token/",
        json_reply(200, {"error": "invalid_grant", "error_description": "Authorization code is expired"}),
    )
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.connect(ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI))

    classified = provider.classify_error(raised.value, Stage.CONNECT)
    assert classified.error_class is ErrorClass.AUTH
    assert classified.code == "token_invalid"


async def test_a_connection_without_a_code_never_reaches_the_platform() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    with pytest.raises(ProviderRejectedError):
        await provider.connect(ConnectRequest(scopes=SCOPES))

    assert fake.requests == []


async def test_refreshing_stores_the_returned_refresh_token_and_keeps_the_open_id() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{API}/oauth/token/",
        token_reply(**{"access_token": "new-access-value-1234567890", "refresh_token": "new-refresh-value-1234567890"}),
    )
    provider, _ = build(fake)

    refreshed = await provider.refresh(account())

    assert refreshed.access_token.get_secret_value() == "new-access-value-1234567890"
    assert refreshed.refresh_token is not None
    assert refreshed.refresh_token.get_secret_value() == "new-refresh-value-1234567890"
    assert refreshed.extra["open_id"] == OPEN_ID
    assert refreshed.expires_at == NOW + timedelta(hours=24)
    assert fake.requests[0].form["grant_type"] == "refresh_token"
    assert fake.requests[0].form["refresh_token"] == REFRESH_VALUE


async def test_a_refresh_answer_without_a_new_token_keeps_the_previous_one() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth/token/", token_reply(refresh_token=None, scope=None))
    provider, _ = build(fake)

    refreshed = await provider.refresh(account())

    assert refreshed.refresh_token is not None
    assert refreshed.refresh_token.get_secret_value() == REFRESH_VALUE
    assert refreshed.scopes == SCOPES


async def test_a_dead_refresh_token_is_an_auth_failure() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth/token/", json_reply(400, {"error": "invalid_grant", "error_description": "gone"}))
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.refresh(account())

    assert provider.classify_error(raised.value, Stage.REFRESH).error_class is ErrorClass.AUTH


async def test_validation_reads_the_creator_identity() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    provider, _ = build(fake)

    result = await provider.validate(account())

    assert result.identity.handle == "motionile"
    assert result.scopes == SCOPES


async def test_revoking_posts_the_access_token_with_the_client_credentials() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth/revoke/", json_reply(200, {}))
    provider, _ = build(fake)

    await provider.revoke(account())

    assert fake.requests[0].form == {
        "client_key": "client-id-1",
        "client_secret": CLIENT_VALUE,
        "token": ACCESS_VALUE,
    }


async def test_limits_expose_the_creator_choices_and_force_private_posting_for_unaudited_clients() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    unaudited, _ = build(fake, audited=False)
    audited, _ = build(fake, audited=True)

    private_only = await unaudited.limits(account())
    everything = await audited.limits(account())

    assert private_only.privacy_options == ("SELF_ONLY",)
    assert everything.privacy_options == ("PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY")
    assert everything.max_duration_ms == 300_000
    assert everything.max_size_bytes == 4_000_000_000
    assert everything.details["stitchDisabled"] is True
    assert everything.details["commentDisabled"] is False
    assert everything.details["creatorNickname"] == "Motionile"
    assert everything.details["audited"] is True
    assert private_only.details["audited"] is False
    assert private_only.details["creatorPrivacyOptions"] == ["PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"]


@pytest.mark.parametrize(
    "missing",
    [
        "privacy_level",
        "disable_comment",
        "disable_duet",
        "disable_stitch",
        "brand_content_toggle",
        "brand_organic_toggle",
    ],
)
async def test_every_required_setting_must_be_chosen_explicitly_with_no_default(missing: str) -> None:
    fake = FakeHttp()
    provider, _ = build(fake)
    chosen = settings()
    del chosen[missing]

    with pytest.raises(ProviderCallError) as raised:
        await provider.prepare(account(), request_for(settings=chosen))

    assert provider.classify_error(raised.value, Stage.PREPARE).error_class is ErrorClass.VALIDATION
    assert fake.requests == []


@pytest.mark.parametrize(
    "bad",
    [{"privacy_level": "EVERYONE"}, {"privacy_level": None}, {"disable_comment": "yes"}, {"brand_content_toggle": 1}],
)
async def test_invalid_setting_values_are_refused_before_any_request(bad: dict[str, Any]) -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError):
        await provider.prepare(account(), request_for(settings=settings(**bad)))

    assert fake.requests == []


@pytest.mark.parametrize(
    ("request_overrides", "video_overrides"),
    [
        ({"caption": "\U0001f600" * 1_101, "hashtags": ()}, {}),
        ({}, {"content_type": "video/x-matroska"}),
        ({}, {"size_bytes": 4_000_000_001}),
        ({}, {"width": 100}),
        ({}, {"height": 5_000}),
        ({}, {"stream": None, "signed_url": None}),
    ],
)
async def test_unacceptable_posts_and_videos_are_refused_before_any_request(
    request_overrides: dict[str, Any], video_overrides: dict[str, Any]
) -> None:
    fake = FakeHttp()
    provider, _ = build(fake)
    source = (
        video(**video_overrides)
        if "stream" not in video_overrides
        else MediaSource(content_type="video/mp4", size_bytes=10)
    )

    with pytest.raises(ProviderCallError):
        await provider.prepare(account(), request_for(video=source, **request_overrides))

    assert fake.requests == []


async def test_a_caption_of_2200_utf16_units_is_accepted() -> None:
    fake = FakeHttp()
    script_publish(fake)
    provider, _ = build(fake)

    await provider.prepare(account(), request_for(caption="\U0001f600" * 1_100, hashtags=()))

    assert len(fake.calls("POST", f"{API}/post/publish/video/init/")) == 1


async def test_a_privacy_choice_the_creator_does_not_offer_is_a_validation_error() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info(privacy_level_options=["SELF_ONLY"]))
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.prepare(account(), request_for())

    classified = provider.classify_error(raised.value, Stage.PREPARE)
    assert classified.error_class is ErrorClass.VALIDATION
    assert fake.calls("POST", f"{API}/post/publish/video/init/") == []


async def test_a_video_longer_than_the_creator_may_post_is_refused() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info(max_video_post_duration_sec=30))
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError):
        await provider.prepare(account(), request_for())

    assert fake.calls("POST", f"{API}/post/publish/video/init/") == []


async def test_unaudited_clients_are_forced_to_private_posting_and_told_so() -> None:
    fake = FakeHttp()
    script_publish(fake)
    provider, _ = build(fake, audited=False)

    handle = await provider.prepare(account(), request_for())

    sent = fake.calls("POST", f"{API}/post/publish/video/init/")[0].json()
    assert sent["post_info"]["privacy_level"] == "SELF_ONLY"
    assert handle.state["warnings"] == ["privacy_forced_self_only"]
    assert handle.state["requestedPrivacy"] == "PUBLIC_TO_EVERYONE"
    assert handle.state["privacyLevel"] == "SELF_ONLY"


async def test_unaudited_clients_that_chose_private_get_no_warning() -> None:
    fake = FakeHttp()
    script_publish(fake)
    provider, _ = build(fake, audited=False)

    handle = await provider.prepare(account(), request_for(settings=settings(privacy_level="SELF_ONLY")))

    assert handle.state["warnings"] == []


@pytest.mark.parametrize("flag", ["brand_content_toggle", "brand_organic_toggle"])
async def test_unaudited_clients_cannot_post_commercial_content(flag: str) -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    provider, _ = build(fake, audited=False)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.prepare(account(), request_for(settings=settings(**{flag: True})))

    assert raised.value.code == "tiktok_commercial_content_requires_audit"
    assert fake.calls("POST", f"{API}/post/publish/video/init/") == []


async def test_branded_content_cannot_be_private() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError):
        await provider.prepare(
            account(), request_for(settings=settings(privacy_level="SELF_ONLY", brand_content_toggle=True))
        )


async def test_the_init_request_carries_the_choice_disclosure_flags_and_the_creator_restrictions() -> None:
    fake = FakeHttp()
    script_publish(fake)
    provider, _ = build(fake)

    handle = await provider.prepare(
        account(),
        request_for(
            settings=settings(
                brand_organic_toggle=True, is_aigc=False, video_cover_timestamp_ms=1500, disable_comment=True
            )
        ),
    )

    (call,) = fake.calls("POST", f"{API}/post/publish/video/init/")
    assert call.json() == {
        "post_info": {
            "title": "How a rainbow forms #physics #optics",
            "privacy_level": "PUBLIC_TO_EVERYONE",
            "disable_comment": True,
            "disable_duet": False,
            "disable_stitch": True,
            "brand_content_toggle": False,
            "brand_organic_toggle": True,
            "is_aigc": False,
            "video_cover_timestamp_ms": 1500,
        },
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": 10_000,
            "chunk_size": CHUNK,
            "total_chunk_count": 2,
        },
    }
    assert call.headers["authorization"] == f"Bearer {ACCESS_VALUE}"
    assert call.headers["content-type"] == "application/json; charset=UTF-8"
    assert handle.state["publishId"] == PUBLISH_ID
    assert handle.state["uploadUrl"] == UPLOAD_URL
    assert handle.state["nextChunk"] == 0
    assert handle.state["creatorUsername"] == "motionile"
    assert fake.calls("POST", f"{API}/post/publish/creator_info/query/")[0].body == b""


async def test_generated_content_is_labelled_by_default() -> None:
    fake = FakeHttp()
    script_publish(fake)
    provider, _ = build(fake)

    await provider.prepare(account(), request_for())

    assert fake.calls("POST", f"{API}/post/publish/video/init/")[0].json()["post_info"]["is_aigc"] is True


async def test_small_videos_are_sent_as_a_single_chunk() -> None:
    fake = FakeHttp()
    script_publish(fake)
    provider, _ = build(fake)
    small = video(MemoryStream(VIDEO_BYTES[:5_000]), size_bytes=5_000)

    await provider.prepare(account(), request_for(video=small))

    source_info = fake.calls("POST", f"{API}/post/publish/video/init/")[0].json()["source_info"]
    assert (source_info["chunk_size"], source_info["total_chunk_count"]) == (5_000, 1)


@pytest.mark.parametrize(
    ("size", "chunk_bytes", "count"),
    [
        (1_000_000, 10_000_000, 1),
        (19_999_999, 10_000_000, 1),
        (20_000_000, 10_000_000, 2),
        (50_000_123, 10_000_000, 5),
        (4_000_000_000, 10_000_000, 400),
    ],
)
def test_chunk_planning_follows_the_documented_floor_rule(size: int, chunk_bytes: int, count: int) -> None:
    plan = plan_chunks(size)

    assert plan.chunk_bytes == (size if count == 1 else chunk_bytes)
    assert plan.count == count
    last_chunk = size - plan.chunk_bytes * (plan.count - 1)
    assert 5_000_000 <= last_chunk < 2 * plan.chunk_bytes or plan.count == 1
    assert 1 <= plan.count <= 1_000


async def test_a_hostile_upload_location_is_refused() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    fake.on("POST", f"{API}/post/publish/video/init/", init_reply(upload_url="https://evil.example.com/upload"))
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError):
        await provider.prepare(account(), request_for())


@pytest.mark.parametrize(
    ("reply", "error_class", "ambiguous", "code"),
    [
        (failure(200, "spam_risk_too_many_posts"), ErrorClass.RATE_LIMITED, False, "daily_limit_reached"),
        (failure(403, "reached_active_user_cap"), ErrorClass.RATE_LIMITED, False, "daily_limit_reached"),
        (failure(429, "rate_limit_exceeded"), ErrorClass.RATE_LIMITED, False, "rate_limit_exceeded"),
        (
            failure(403, "unaudited_client_can_only_post_to_private_accounts"),
            ErrorClass.REJECTED,
            False,
            "unaudited_client",
        ),
        (failure(403, "spam_risk_user_banned_from_posting"), ErrorClass.REJECTED, False, "posting_blocked"),
        (failure(200, "invalid_param"), ErrorClass.VALIDATION, False, "invalid_request"),
        (failure(403, "privacy_level_option_mismatch"), ErrorClass.VALIDATION, False, "invalid_request"),
        (failure(403, "url_ownership_unverified"), ErrorClass.VALIDATION, False, "invalid_request"),
        (failure(401, "access_token_invalid"), ErrorClass.AUTH, False, "token_invalid"),
        (failure(403, "scope_not_authorized"), ErrorClass.AUTH, False, "scope_not_authorized"),
        (failure(500, "internal_error"), ErrorClass.TRANSIENT, True, "platform_unavailable"),
        (failure(200, "something_new"), ErrorClass.REJECTED, False, "platform_rejected"),
        (httpx.Response(503), ErrorClass.TRANSIENT, True, "platform_transient"),
        (httpx.ReadTimeout("slow"), ErrorClass.TRANSIENT, True, "platform_timeout"),
    ],
)
async def test_errors_are_read_from_the_body_even_on_http_200_and_classified(
    reply: httpx.Response | Exception, error_class: ErrorClass, ambiguous: bool, code: str
) -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    fake.on("POST", f"{API}/post/publish/video/init/", reply)
    provider, _ = build(fake)

    with pytest.raises(Exception) as raised:  # noqa: PT011
        await provider.prepare(account(), request_for())

    classified = provider.classify_error(raised.value, Stage.PREPARE)
    assert (classified.error_class, classified.ambiguous, classified.code) == (error_class, ambiguous, code)


async def test_wait_times_for_rate_limited_calls_follow_the_documented_windows() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", failure(200, "spam_risk_too_many_posts"))
    provider, _ = build(fake)
    with pytest.raises(ProviderCallError) as daily:
        await provider.prepare(account(), request_for())

    throttled = FakeHttp()
    throttled.on("POST", f"{API}/post/publish/creator_info/query/", failure(429, "rate_limit_exceeded"))
    second, _ = build(throttled)
    with pytest.raises(ProviderCallError) as burst:
        await second.prepare(account(), request_for())

    assert provider.classify_error(daily.value, Stage.PREPARE).retry_after == timedelta(hours=24)
    assert second.classify_error(burst.value, Stage.PREPARE).retry_after == timedelta(seconds=90)


async def test_chunks_are_put_with_content_range_headers_and_checkpointed() -> None:
    fake = FakeHttp()
    script_publish(fake)
    provider, _ = build(fake)
    sink = RecordingSink()
    request = request_for()
    handle = await provider.prepare(account(), request)

    done = await provider.upload(account(), handle, request, sink)

    puts = fake.calls("PUT")
    assert [put.headers["content-range"] for put in puts] == ["bytes 0-3999/10000", "bytes 4000-9999/10000"]
    assert [len(put.body) for put in puts] == [4_000, 6_000]
    assert b"".join(put.body for put in puts) == VIDEO_BYTES
    assert all(put.headers["content-type"] == "video/mp4" for put in puts)
    assert all(put.url == UPLOAD_URL for put in puts)
    assert all("authorization" not in put.headers for put in puts)
    assert [saved.state["nextChunk"] for saved in sink.saved][:2] == [1, 2]
    assert [saved.bytes_sent for saved in sink.saved][:2] == [4_000, 10_000]
    assert done.completed
    assert done.bytes_sent == 10_000


async def test_an_interrupted_upload_resumes_after_the_last_confirmed_chunk() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    fake.on("POST", f"{API}/post/publish/video/init/", init_reply())

    def put(request: RecordedRequest) -> httpx.Response:
        if request.headers["content-range"].startswith("bytes 4000"):
            raise httpx.ReadTimeout("slow")
        return empty_reply(206)

    fake.on("PUT", UPLOAD_HOST, put)
    provider, _ = build(fake)
    sink = RecordingSink()
    request = request_for()
    handle = await provider.prepare(account(), request)

    with pytest.raises(httpx.ReadTimeout):
        await provider.upload(account(), handle, request, sink)

    checkpoint = sink.saved[-1]
    assert checkpoint.state["nextChunk"] == 1

    resumed = FakeHttp()
    resumed.on("POST", f"{API}/post/publish/status/fetch/", status_reply("PROCESSING_UPLOAD", uploaded_bytes=4_000))
    resumed.on("PUT", UPLOAD_HOST, empty_reply(201))
    second, _ = build(resumed)
    stream = MemoryStream(VIDEO_BYTES)
    done = await second.upload(account(), checkpoint, request_for(video=video(stream)), sink)

    assert [put.headers["content-range"] for put in resumed.calls("PUT")] == ["bytes 4000-9999/10000"]
    assert stream.offsets == [4_000]
    assert resumed.calls("POST", f"{API}/post/publish/video/init/") == []
    assert done.completed


async def test_resuming_skips_chunks_the_platform_already_holds() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/status/fetch/", status_reply("PROCESSING_UPLOAD", uploaded_bytes=10_000))
    provider, _ = build(fake)
    state = {
        "publishId": PUBLISH_ID,
        "source": "FILE_UPLOAD",
        "uploadUrl": UPLOAD_URL,
        "uploadExpiresAt": (NOW + timedelta(minutes=30)).isoformat(),
        "total": 10_000,
        "chunkBytes": CHUNK,
        "totalChunks": 2,
        "nextChunk": 1,
    }

    done = await provider.upload(account(), UploadHandle(state=state, bytes_sent=4_000), request_for(), RecordingSink())

    assert fake.calls("PUT") == []
    assert done.completed


async def test_resuming_trusts_the_platform_position_when_it_is_ahead_of_the_checkpoint() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/status/fetch/", status_reply("PROCESSING_UPLOAD", uploaded_bytes=4_000))
    fake.on("PUT", UPLOAD_HOST, empty_reply(201))
    provider, _ = build(fake)
    state = {
        "publishId": PUBLISH_ID,
        "source": "FILE_UPLOAD",
        "uploadUrl": UPLOAD_URL,
        "uploadExpiresAt": (NOW + timedelta(minutes=30)).isoformat(),
        "total": 10_000,
        "chunkBytes": CHUNK,
        "totalChunks": 2,
        "nextChunk": 1,
    }

    await provider.upload(account(), UploadHandle(state=state), request_for(), RecordingSink())

    assert [put.headers["content-range"] for put in fake.calls("PUT")] == ["bytes 4000-9999/10000"]


async def test_an_expired_upload_url_starts_a_fresh_publish_with_the_stored_post_info() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{API}/post/publish/video/init/",
        init_reply("v_pub_file~v2-2.new", f"{UPLOAD_HOST}/upload/?upload_id=9"),
    )
    fake.on("PUT", UPLOAD_HOST, empty_reply(206))
    provider, _ = build(fake)
    post_info: dict[str, JsonValue] = {"title": "kept", "privacy_level": "SELF_ONLY"}
    state: dict[str, JsonValue] = {
        "publishId": "v_pub_file~v2-1.old",
        "source": "FILE_UPLOAD",
        "uploadUrl": UPLOAD_URL,
        "uploadExpiresAt": (NOW - timedelta(minutes=1)).isoformat(),
        "postInfo": post_info,
        "total": 10_000,
        "chunkBytes": CHUNK,
        "totalChunks": 2,
        "nextChunk": 1,
    }

    done = await provider.upload(account(), UploadHandle(state=state), request_for(), RecordingSink())

    init = fake.calls("POST", f"{API}/post/publish/video/init/")[0].json()
    assert init["post_info"] == post_info
    assert done.state["publishId"] == "v_pub_file~v2-2.new"
    assert [put.headers["content-range"] for put in fake.calls("PUT")] == [
        "bytes 0-3999/10000",
        "bytes 4000-9999/10000",
    ]
    assert all(put.url.startswith(f"{UPLOAD_HOST}/upload/?upload_id=9") for put in fake.calls("PUT"))


async def test_a_pull_publish_hands_over_a_signed_url_and_uploads_nothing() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    fake.on("POST", f"{API}/post/publish/video/init/", init_reply(upload_url=None))
    provider, _ = build(fake)
    sink = RecordingSink()
    source = MediaSource(
        content_type="video/mp4",
        size_bytes=10_000,
        signed_url="https://cdn.motionile.test/media/u/1/v.mp4?Signature=abc",
        duration_ms=45_000,
    )
    request = request_for(video=source)

    handle = await provider.prepare(account(), request)
    done = await provider.upload(account(), handle, request, sink)

    sent = fake.calls("POST", f"{API}/post/publish/video/init/")[0].json()
    assert sent["source_info"] == {
        "source": "PULL_FROM_URL",
        "video_url": "https://cdn.motionile.test/media/u/1/v.mp4?Signature=abc",
    }
    assert handle.state["source"] == "PULL_FROM_URL"
    assert "uploadUrl" not in handle.state
    assert done.completed
    assert fake.calls("PUT") == []


async def test_publishing_polls_until_the_post_is_complete_and_builds_the_public_link() -> None:
    fake = FakeHttp()
    script_publish(
        fake,
        status_reply("PROCESSING_UPLOAD"),
        status_reply("PROCESSING_DOWNLOAD"),
        status_reply("PUBLISH_COMPLETE", publicaly_available_post_id=[7_123_456_789_012_345_678]),
    )
    provider, sleeps = build(fake)
    request = request_for()
    handle = await provider.prepare(account(), request)
    handle = await provider.upload(account(), handle, request, RecordingSink())

    result = await provider.publish(account(), handle, request)

    assert result.external_post_id == "7123456789012345678"
    assert result.external_url == "https://www.tiktok.com/@motionile/video/7123456789012345678"
    assert result.state["publiclyAvailable"] is True
    assert sleeps.delays == [3.0, 5.0]
    assert fake.calls("POST", f"{API}/post/publish/status/fetch/")[0].json() == {"publish_id": PUBLISH_ID}


async def test_a_private_post_completes_without_a_public_identifier_or_link() -> None:
    fake = FakeHttp()
    script_publish(fake, status_reply("PUBLISH_COMPLETE", publicaly_available_post_id=[]))
    provider, _ = build(fake, audited=False)
    request = request_for()
    handle = await provider.prepare(account(), request)
    handle = await provider.upload(account(), handle, request, RecordingSink())

    result = await provider.publish(account(), handle, request)

    assert result.external_post_id == PUBLISH_ID
    assert result.external_url is None
    assert result.state["publiclyAvailable"] is False
    assert result.state["warnings"] == ["privacy_forced_self_only"]
    assert result.state["privacyLevel"] == "SELF_ONLY"


@pytest.mark.parametrize(
    ("reason", "error_class", "ambiguous"),
    [
        ("duration_check_failed", ErrorClass.VALIDATION, False),
        ("frame_rate_check_failed", ErrorClass.VALIDATION, False),
        ("picture_size_check_failed", ErrorClass.VALIDATION, False),
        ("auth_removed", ErrorClass.AUTH, False),
        ("spam_risk", ErrorClass.REJECTED, False),
        ("spam_risk_text", ErrorClass.REJECTED, False),
        ("spam_risk_user_banned_from_posting", ErrorClass.REJECTED, False),
        ("publish_cancelled", ErrorClass.REJECTED, False),
        ("spam_risk_too_many_posts", ErrorClass.RATE_LIMITED, False),
        ("internal", ErrorClass.TRANSIENT, True),
        ("video_pull_failed", ErrorClass.TRANSIENT, True),
    ],
)
async def test_failed_publications_are_classified_by_their_fail_reason(
    reason: str, error_class: ErrorClass, ambiguous: bool
) -> None:
    fake = FakeHttp()
    script_publish(fake, status_reply("FAILED", fail_reason=reason))
    provider, _ = build(fake)
    request = request_for()
    handle = await provider.prepare(account(), request)
    handle = await provider.upload(account(), handle, request, RecordingSink())

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(account(), handle, request)

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (error_class, ambiguous)


async def test_a_post_that_is_still_processing_is_left_for_status_reconciliation() -> None:
    fake = FakeHttp()
    script_publish(fake, status_reply("PROCESSING_UPLOAD"))
    provider, sleeps = build(fake)
    request = request_for()
    handle = await provider.prepare(account(), request)
    handle = await provider.upload(account(), handle, request, RecordingSink())

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(account(), handle, request)

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert classified.error_class is ErrorClass.TRANSIENT
    assert classified.ambiguous
    assert classified.code == "publish_pending"
    assert sleeps.delays == [3.0, 5.0, 8.0, 13.0, 20.0]
    assert len(fake.calls("POST", f"{API}/post/publish/status/fetch/")) == 6


async def test_publishing_requires_a_finished_upload() -> None:
    provider, _ = build(FakeHttp())

    with pytest.raises(ProviderRejectedError):
        await provider.publish(account(), UploadHandle(state={"publishId": PUBLISH_ID}), request_for())


def known_handle(**overrides: Any) -> UploadHandle:
    state: dict[str, Any] = {
        "publishId": PUBLISH_ID,
        "creatorUsername": "motionile",
        "privacyLevel": "PUBLIC_TO_EVERYONE",
    }
    state.update(overrides)
    return UploadHandle(state=state, completed=True)


def window() -> StatusQuery:
    return StatusQuery(window_start=NOW - timedelta(minutes=30), window_end=NOW, handle=known_handle())


async def test_the_publish_id_is_the_authoritative_way_to_resolve_an_unknown_outcome() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{API}/post/publish/status/fetch/",
        status_reply("PROCESSING_UPLOAD"),
        status_reply("PUBLISH_COMPLETE", publicaly_available_post_id=[42]),
        status_reply("FAILED", fail_reason="duration_check_failed"),
        failure(400, "invalid_publish_id"),
    )
    provider, _ = build(fake)

    processing = await provider.fetch_status(account(), window())
    published = await provider.fetch_status(account(), window())
    failed = await provider.fetch_status(account(), window())
    unknown = await provider.fetch_status(account(), window())

    assert processing.state is PostState.PROCESSING
    assert published.state is PostState.PUBLISHED
    assert (published.external_post_id, published.external_url) == ("42", "https://www.tiktok.com/@motionile/video/42")
    assert (failed.state, failed.detail) == (PostState.FAILED, "duration_check_failed")
    assert (unknown.state, unknown.detail) == (PostState.NOT_FOUND, "invalid_publish_id")


async def test_a_failure_reason_that_echoes_a_credential_is_scrubbed_before_it_leaves_the_provider() -> None:
    fake = FakeHttp()
    echoed = "rejected for Bearer act.abcdefghijklmnopqrstuvwxyz123456"
    fake.on("POST", f"{API}/post/publish/status/fetch/", status_reply("FAILED", fail_reason=echoed))
    provider, _ = build(fake)

    failed = await provider.fetch_status(account(), window())

    assert failed.state is PostState.FAILED
    assert failed.detail is not None
    assert "abcdefghijklmnopqrstuvwxyz" not in failed.detail
    assert "[redacted]" in failed.detail


async def test_a_known_publish_id_can_be_passed_without_the_handle() -> None:
    fake = FakeHttp()
    fake.on(
        "POST", f"{API}/post/publish/status/fetch/", status_reply("PUBLISH_COMPLETE", publicaly_available_post_id=[])
    )
    provider, _ = build(fake)

    result = await provider.fetch_status(
        account(), StatusQuery(window_start=NOW, window_end=NOW, external_post_id=PUBLISH_ID)
    )

    assert result.state is PostState.PUBLISHED
    assert result.external_post_id == PUBLISH_ID
    assert result.external_url is None


async def test_without_a_publish_id_or_the_listing_scope_the_outcome_is_unresolvable() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    result = await provider.fetch_status(
        account(), StatusQuery(window_start=NOW, window_end=NOW, caption="How a rainbow forms")
    )

    assert (result.state, result.detail) == (PostState.NOT_FOUND, "unresolvable")
    assert fake.requests == []


async def test_with_the_listing_scope_a_lost_publish_is_matched_by_caption_and_creation_time() -> None:
    fake = FakeHttp()
    created = int((NOW - timedelta(minutes=5)).timestamp())
    fake.on(
        "POST",
        f"{API}/video/list/",
        ok(
            {
                "videos": [
                    {"id": "1", "title": "Older", "create_time": created - 86_400},
                    {
                        "id": "2",
                        "title": "How a rainbow forms #physics",
                        "create_time": created,
                        "share_url": "https://www.tiktok.com/@motionile/video/2",
                    },
                ],
                "has_more": False,
            }
        ),
    )
    provider, _ = build(fake)
    context = account(scopes=(*SCOPES, "video.list"))

    result = await provider.fetch_status(
        context, StatusQuery(window_start=NOW - timedelta(minutes=30), window_end=NOW, caption="How a rainbow forms")
    )

    assert result.state is PostState.PUBLISHED
    assert result.external_post_id == "2"
    assert result.external_url == "https://www.tiktok.com/@motionile/video/2"
    sent = fake.requests[0]
    assert sent.query == {"fields": "id,title,create_time,share_url"}
    assert sent.json() == {"max_count": 20}


async def test_the_listing_reports_ambiguity_and_absence() -> None:
    fake = FakeHttp()
    created = int((NOW - timedelta(minutes=5)).timestamp())
    fake.on(
        "POST",
        f"{API}/video/list/",
        ok({"videos": [{"id": "1", "title": "How a rainbow forms", "create_time": created}] * 2}),
        ok({"videos": []}),
    )
    provider, _ = build(fake)
    context = account(scopes=(*SCOPES, "video.list"))
    query = StatusQuery(window_start=NOW - timedelta(minutes=30), window_end=NOW, caption="How a rainbow forms")

    ambiguous = await provider.fetch_status(context, query)
    absent = await provider.fetch_status(context, query)

    assert (ambiguous.state, ambiguous.detail) == (PostState.NOT_FOUND, "ambiguous_match")
    assert (absent.state, absent.detail) == (PostState.NOT_FOUND, None)


async def test_tokens_and_upload_credentials_stay_out_of_errors() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/post/publish/creator_info/query/", creator_info())
    fake.on(
        "POST", f"{API}/post/publish/video/init/", failure(401, "access_token_invalid", f"bad token {ACCESS_VALUE}")
    )
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.prepare(account(), request_for())

    assert ACCESS_VALUE not in provider.classify_error(raised.value, Stage.PREPARE).message


async def test_only_the_two_tiktok_hosts_are_reachable() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    with pytest.raises(OutboundRequestBlockedError):
        await provider.http.request("GET", "https://www.tiktok.com/v2/auth/authorize/")

    assert fake.requests == []
