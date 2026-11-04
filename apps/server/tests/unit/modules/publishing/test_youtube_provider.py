import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.google_http import (
    FakeGoogle,
    MemoryStream,
    RecordingSink,
    empty_reply,
    json_reply,
)

from motionile.core.clock import FrozenClock
from motionile.modules.publishing import Platform
from motionile.modules.publishing.providers import (
    AccountContext,
    AuthorizationRequest,
    ClientCredentials,
    ConnectRequest,
    ErrorClass,
    JsonValue,
    MediaSource,
    PostState,
    ProviderCallError,
    ProviderConfig,
    ProviderRejectedError,
    PublishRequest,
    Stage,
    StatusQuery,
    TokenSet,
    UploadHandle,
    YouTubeProvider,
    provider_registry,
)
from motionile.modules.publishing.providers import youtube as youtube_module
from motionile.modules.publishing.scopes import scopes_for

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
TARGET = UUID("01939a5e-0000-7000-8000-0000000000f1")
ACCOUNT = UUID("01939a5e-0000-7000-8000-0000000000f2")
ACCESS = "ya29.a0AfH6SMBaccesstokenvalue0123456789"
REFRESH = "1//0gRefreshTokenValue0123456789abcdef"
APP_KEY = "client-secret-value-0123456789"
REDIRECT = "https://api.motionile.test/v1/publishing/oauth/youtube/callback"
SCOPES = scopes_for(Platform.YOUTUBE)
FORCE_SSL = "https://www.googleapis.com/auth/youtube.force-ssl"
CHANNEL_ID = "UC_channel_1"
UPLOADS = "UU_channel_1"
SESSION = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&upload_id=session-1"
INIT_URL = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable"
EXCHANGE_URL = "https://oauth2.googleapis.com/token"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
PLAYLIST_ITEMS_URL = "https://www.googleapis.com/youtube/v3/playlistItems"
THUMBNAIL_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
CAPTIONS_URL = "https://www.googleapis.com/upload/youtube/v3/captions"
UNIT = 256 * 1024

CHANNEL_LIST = {
    "kind": "youtube#channelListResponse",
    "items": [
        {
            "id": CHANNEL_ID,
            "snippet": {
                "title": "Motionile Explains",
                "customUrl": "@motionile",
                "thumbnails": {"default": {"url": "https://yt3.ggpht.com/avatar=s88", "width": 88, "height": 88}},
            },
            "contentDetails": {"relatedPlaylists": {"uploads": UPLOADS}},
            "status": {"longUploadsStatus": "allowed"},
        }
    ],
}

VALID_SETTINGS: dict[str, JsonValue] = {
    "privacy_status": "public",
    "made_for_kids": False,
    "category_id": "27",
    "tags": ["explainer", "science fun"],
}


def token_reply(scopes: tuple[str, ...] = SCOPES, *, refresh: bool = True) -> httpx.Response:
    body: dict[str, JsonValue] = {
        "access_token": ACCESS,
        "expires_in": 3920,
        "scope": " ".join(scopes),
        "token_type": "Bearer",
    }
    if refresh:
        body["refresh_token"] = REFRESH
    return json_reply(200, body)


def make_provider(fake: FakeGoogle, *, audited: bool = True) -> YouTubeProvider:
    config = ProviderConfig(
        platform=Platform.YOUTUBE,
        client=ClientCredentials("client-id-1", SecretStr(APP_KEY)),
        redirect_uri=REDIRECT,
        audited=audited,
    )
    provider = YouTubeProvider(config, fake.client(YouTubeProvider.descriptor.allowed_hosts or ()))
    provider.clock = FrozenClock(NOW)
    return provider


def make_context(*, scopes: tuple[str, ...] = SCOPES, metadata: dict[str, JsonValue] | None = None) -> AccountContext:
    return AccountContext(
        account_id=ACCOUNT,
        external_account_id=CHANNEL_ID,
        tokens=TokenSet(access_token=SecretStr(ACCESS), refresh_token=SecretStr(REFRESH), scopes=scopes),
        account_type="channel",
        handle="@motionile",
        scopes=scopes,
        metadata={"uploadsPlaylistId": UPLOADS} if metadata is None else metadata,
    )


@dataclass(frozen=True)
class Shape:
    size: int | None = None
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None


def make_request(
    data: bytes = b"v" * 1000,
    *,
    settings: dict[str, JsonValue] | None = None,
    thumbnail: MediaSource | None = None,
    subtitles: bytes | None = None,
    shape: Shape | None = None,
) -> tuple[PublishRequest, MemoryStream]:
    stream = MemoryStream(data)
    shape = shape or Shape()
    video = MediaSource(
        content_type="video/mp4",
        size_bytes=len(data) if shape.size is None else shape.size,
        stream=stream,
        duration_ms=shape.duration_ms,
        width=shape.width,
        height=shape.height,
    )
    request = PublishRequest(
        target_id=TARGET,
        title="How rainbows form",
        caption="A short explainer about light.",
        hashtags=("science", "#physics"),
        video=video,
        thumbnail=thumbnail,
        subtitles=subtitles,
        settings=VALID_SETTINGS if settings is None else settings,
    )
    return request, stream


def video_body(video_id: str = "vid-1", privacy: str = "private", upload_status: str = "uploaded") -> dict[str, object]:
    return {
        "kind": "youtube#video",
        "id": video_id,
        "snippet": {
            "title": "How rainbows form",
            "description": "A short explainer about light.\n\n#science #physics",
            "publishedAt": "2026-11-02T12:01:00Z",
        },
        "status": {"uploadStatus": upload_status, "privacyStatus": privacy},
    }


def completed_handle(**state: JsonValue) -> UploadHandle:
    base: dict[str, JsonValue] = {
        "sessionUri": SESSION,
        "videoId": "vid-1",
        "privacyStatus": "public",
        "requestedPrivacy": "public",
    }
    return UploadHandle(state={**base, **state}, bytes_sent=1000, completed=True)


def error_reply(status: int, reason: str, message: str = "The platform said no.") -> httpx.Response:
    return json_reply(
        status,
        {"error": {"code": status, "message": message, "errors": [{"domain": "youtube", "reason": reason}]}},
    )


def test_both_google_providers_register_themselves_when_the_package_loads() -> None:
    assert provider_registry.has(Platform.YOUTUBE)
    assert provider_registry.has(Platform.BLOGGER)
    descriptor = provider_registry.descriptor(Platform.YOUTUBE)
    assert descriptor.uses_pkce
    assert descriptor.revocable
    assert descriptor.allowed_hosts == ("accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com")


def test_the_authorization_url_asks_for_offline_access_with_pkce_and_only_youtube_scopes() -> None:
    provider = make_provider(FakeGoogle())

    url = provider.authorization_url(
        AuthorizationRequest(state="state-1", redirect_uri=REDIRECT, scopes=SCOPES, code_challenge="challenge-1")
    )

    parts = urlsplit(url)
    query = parse_qs(parts.query)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://accounts.google.com/o/oauth2/v2/auth"
    assert query["client_id"] == ["client-id-1"]
    assert query["response_type"] == ["code"]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["state"] == ["state-1"]
    assert query["redirect_uri"] == [REDIRECT]
    assert query["code_challenge"] == ["challenge-1"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"][0].split() == list(SCOPES)
    assert "include_granted_scopes" not in query
    assert "blogger" not in url
    assert APP_KEY not in url


def test_an_unconfigured_platform_cannot_build_an_authorization_url() -> None:
    provider = YouTubeProvider(ProviderConfig(platform=Platform.YOUTUBE), FakeGoogle().client(("accounts.google.com",)))

    with pytest.raises(ProviderRejectedError) as raised:
        provider.authorization_url(AuthorizationRequest(state="s", redirect_uri=REDIRECT, scopes=SCOPES))

    assert raised.value.code == "platform_not_configured"


async def test_connecting_exchanges_the_code_and_reads_the_channel_identity() -> None:
    fake = FakeGoogle()
    fake.on("POST", EXCHANGE_URL, token_reply())
    fake.on("GET", CHANNELS_URL, json_reply(200, CHANNEL_LIST))
    provider = make_provider(fake)

    result = await provider.connect(
        ConnectRequest(scopes=SCOPES, code="auth-code-1", redirect_uri=REDIRECT, code_verifier=SecretStr("verifier-1"))
    )

    exchange = fake.calls("POST", EXCHANGE_URL)[0]
    assert exchange.headers["content-type"] == "application/x-www-form-urlencoded"
    assert exchange.form == {
        "grant_type": "authorization_code",
        "code": "auth-code-1",
        "redirect_uri": REDIRECT,
        "client_id": "client-id-1",
        "client_secret": APP_KEY,
        "code_verifier": "verifier-1",
    }
    listing = fake.calls("GET", CHANNELS_URL)[0]
    assert listing.query == {
        "part": "snippet,contentDetails,status",
        "mine": "true",
        "maxResults": "50",
    }
    assert listing.headers["authorization"] == f"Bearer {ACCESS}"
    assert len(result.accounts) == 1
    draft = result.accounts[0]
    assert draft.identity.external_id == CHANNEL_ID
    assert draft.identity.handle == "@motionile"
    assert draft.identity.display_name == "Motionile Explains"
    assert draft.identity.avatar_url == "https://yt3.ggpht.com/avatar=s88"
    assert draft.identity.account_type == "channel"
    assert draft.identity.metadata == {"uploadsPlaylistId": UPLOADS, "longUploadsStatus": "allowed"}
    assert draft.tokens.access_token.get_secret_value() == ACCESS
    assert draft.tokens.refresh_token is not None
    assert draft.tokens.refresh_token.get_secret_value() == REFRESH
    assert draft.tokens.expires_at == NOW + timedelta(seconds=3920)
    assert draft.tokens.scopes == SCOPES


async def test_a_channel_avatar_that_is_not_https_is_dropped() -> None:
    fake = FakeGoogle()
    fake.on("POST", EXCHANGE_URL, token_reply())
    channel = json.loads(json.dumps(CHANNEL_LIST))
    channel["items"][0]["snippet"]["thumbnails"]["default"]["url"] = "http://yt3.ggpht.com/avatar"
    fake.on("GET", CHANNELS_URL, json_reply(200, channel))

    result = await make_provider(fake).connect(ConnectRequest(scopes=SCOPES, code="c", redirect_uri=REDIRECT))

    assert result.accounts[0].identity.avatar_url is None


@pytest.mark.parametrize(
    ("granted", "code"),
    [
        (SCOPES[:1], "youtube_scopes_missing"),
        ((*SCOPES, "https://www.googleapis.com/auth/blogger"), "youtube_scopes_unexpected"),
        ((*SCOPES, FORCE_SSL), "youtube_scopes_unexpected"),
    ],
)
async def test_connecting_rejects_a_token_whose_scopes_differ_from_the_request(
    granted: tuple[str, ...], code: str
) -> None:
    fake = FakeGoogle()
    fake.on("POST", EXCHANGE_URL, token_reply(granted))
    provider = make_provider(fake)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(ConnectRequest(scopes=SCOPES, code="c", redirect_uri=REDIRECT))

    assert raised.value.code == code
    assert fake.calls("GET") == []


async def test_connecting_requires_a_refresh_token_and_a_channel() -> None:
    no_refresh = FakeGoogle()
    no_refresh.on("POST", EXCHANGE_URL, token_reply(refresh=False))
    with pytest.raises(ProviderRejectedError) as missing:
        await make_provider(no_refresh).connect(ConnectRequest(scopes=SCOPES, code="c", redirect_uri=REDIRECT))
    assert missing.value.code == "youtube_refresh_token_missing"

    no_channel = FakeGoogle()
    no_channel.on("POST", EXCHANGE_URL, token_reply())
    no_channel.on("GET", CHANNELS_URL, json_reply(200, {"kind": "youtube#channelListResponse"}))
    with pytest.raises(ProviderRejectedError) as empty:
        await make_provider(no_channel).connect(ConnectRequest(scopes=SCOPES, code="c", redirect_uri=REDIRECT))
    assert empty.value.code == "youtube_channel_required"


async def test_an_expired_authorization_code_is_classified_as_an_auth_failure() -> None:
    fake = FakeGoogle()
    fake.on(
        "POST",
        EXCHANGE_URL,
        json_reply(400, {"error": "invalid_grant", "error_description": "Bad Request"}),
    )
    provider = make_provider(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.connect(ConnectRequest(scopes=SCOPES, code="c", redirect_uri=REDIRECT))

    classified = provider.classify_error(raised.value, Stage.CONNECT)
    assert (classified.error_class, classified.code) == (ErrorClass.AUTH, "token_revoked")
    assert raised.value.platform_code == "invalid_grant"


async def test_connecting_without_a_code_is_a_denial() -> None:
    with pytest.raises(ProviderRejectedError) as raised:
        await make_provider(FakeGoogle()).connect(ConnectRequest(scopes=SCOPES))

    assert raised.value.code == "authorization_denied"


async def test_refreshing_keeps_the_refresh_token_and_reads_the_new_expiry() -> None:
    fake = FakeGoogle()
    fake.on(
        "POST",
        EXCHANGE_URL,
        json_reply(200, {"access_token": "ya29.a0AfH6SMBrefreshedaccesstoken0123456", "expires_in": 3599}),
    )

    tokens = await make_provider(fake).refresh(make_context())

    assert fake.calls("POST")[0].form == {
        "grant_type": "refresh_token",
        "refresh_token": REFRESH,
        "client_id": "client-id-1",
        "client_secret": APP_KEY,
    }
    assert tokens.access_token.get_secret_value().startswith("ya29.a0AfH6SMBrefreshed")
    assert tokens.refresh_token is not None
    assert tokens.refresh_token.get_secret_value() == REFRESH
    assert tokens.expires_at == NOW + timedelta(seconds=3599)
    assert tokens.scopes == SCOPES


async def test_a_revoked_refresh_token_is_classified_as_an_auth_failure() -> None:
    fake = FakeGoogle()
    fake.on("POST", EXCHANGE_URL, json_reply(400, {"error": "invalid_grant", "error_description": "Token expired"}))
    provider = make_provider(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.refresh(make_context())

    assert provider.classify_error(raised.value, Stage.REFRESH).error_class is ErrorClass.AUTH


async def test_validating_finds_the_connected_channel_or_rejects_a_missing_one() -> None:
    fake = FakeGoogle()
    fake.on("GET", CHANNELS_URL, json_reply(200, CHANNEL_LIST))
    provider = make_provider(fake)

    result = await provider.validate(make_context())

    assert result.identity.external_id == CHANNEL_ID
    assert result.scopes == SCOPES

    other = AccountContext(
        account_id=ACCOUNT,
        external_account_id="UC_someone_else",
        tokens=make_context().tokens,
        scopes=SCOPES,
    )
    with pytest.raises(ProviderRejectedError) as raised:
        await provider.validate(other)
    assert raised.value.code == "youtube_channel_missing"


async def test_revoking_posts_the_refresh_token_and_tolerates_an_already_revoked_token() -> None:
    fake = FakeGoogle()
    fake.on("POST", "https://oauth2.googleapis.com/revoke", empty_reply(200))
    await make_provider(fake).revoke(make_context())
    assert fake.calls("POST")[0].form == {"token": REFRESH}

    gone = FakeGoogle()
    gone.on("POST", "https://oauth2.googleapis.com/revoke", json_reply(400, {"error": "invalid_token"}))
    await make_provider(gone).revoke(make_context())

    broken = FakeGoogle()
    broken.on("POST", "https://oauth2.googleapis.com/revoke", json_reply(503, {"error": "backendError"}))
    with pytest.raises(ProviderCallError):
        await make_provider(broken).revoke(make_context())


async def test_limits_offer_only_private_until_the_project_is_audited() -> None:
    unaudited = await make_provider(FakeGoogle(), audited=False).limits(make_context())
    audited = await make_provider(FakeGoogle(), audited=True).limits(make_context())

    assert unaudited.privacy_options == ("private",)
    assert unaudited.details["audited"] is False
    assert audited.privacy_options == ("private", "unlisted", "public")
    assert audited.details["shortsMaxDurationMs"] == 180_000


async def test_preparing_starts_a_resumable_session_with_the_mandatory_metadata() -> None:
    fake = FakeGoogle()
    fake.on("POST", INIT_URL, empty_reply(200, {"Location": SESSION}))
    request, _ = make_request()

    handle = await make_provider(fake).prepare(make_context(), request)

    call = fake.calls("POST", INIT_URL)[0]
    assert call.query == {"uploadType": "resumable", "part": "snippet,status"}
    assert call.path == "https://www.googleapis.com/upload/youtube/v3/videos"
    assert call.headers["authorization"] == f"Bearer {ACCESS}"
    assert call.headers["content-type"] == "application/json; charset=UTF-8"
    assert call.headers["x-upload-content-length"] == "1000"
    assert call.headers["x-upload-content-type"] == "video/mp4"
    assert call.json() == {
        "snippet": {
            "title": "How rainbows form",
            "description": "A short explainer about light.\n\n#science #physics",
            "categoryId": "27",
            "tags": ["explainer", "science fun"],
        },
        "status": {
            "privacyStatus": "public",
            "embeddable": True,
            "license": "youtube",
            "selfDeclaredMadeForKids": False,
        },
    }
    assert handle.state == {
        "sessionUri": SESSION,
        "total": 1000,
        "contentType": "video/mp4",
        "privacyStatus": "public",
        "requestedPrivacy": "public",
    }
    assert handle.bytes_sent == 0
    assert not handle.completed


async def test_an_unaudited_project_always_uploads_as_private_and_remembers_the_request() -> None:
    fake = FakeGoogle()
    fake.on("POST", INIT_URL, empty_reply(200, {"Location": SESSION}))
    request, _ = make_request()

    handle = await make_provider(fake, audited=False).prepare(make_context(), request)

    assert fake.calls("POST", INIT_URL)[0].json()["status"]["privacyStatus"] == "private"
    assert handle.state["privacyStatus"] == "private"
    assert handle.state["requestedPrivacy"] == "public"


async def test_the_synthetic_media_disclosure_is_sent_only_when_given() -> None:
    fake = FakeGoogle()
    fake.on("POST", INIT_URL, empty_reply(200, {"Location": SESSION}))
    request, _ = make_request(settings={**VALID_SETTINGS, "contains_synthetic_media": True, "made_for_kids": True})

    await make_provider(fake).prepare(make_context(), request)

    status = fake.calls("POST")[0].json()["status"]
    assert status["containsSyntheticMedia"] is True
    assert status["selfDeclaredMadeForKids"] is True


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"made_for_kids": None}, "required"),
        ({"made_for_kids": "no"}, "required"),
        ({"privacy_status": None}, "invalidVideoMetadata"),
        ({"privacy_status": "secret"}, "invalidVideoMetadata"),
        ({"category_id": None}, "invalidCategoryId"),
        ({"category_id": "music"}, "invalidCategoryId"),
        ({"tags": "science"}, "invalidTags"),
        ({"tags": [""]}, "invalidTags"),
        ({"tags": [5]}, "invalidTags"),
        ({"tags": ["a" * 300, "b" * 300]}, "invalidTags"),
    ],
)
async def test_mandatory_settings_are_enforced_before_any_request(changes: dict[str, JsonValue], reason: str) -> None:
    settings: dict[str, JsonValue] = {
        key: value for key, value in {**VALID_SETTINGS, **changes}.items() if value is not None
    }
    request, _ = make_request(settings=settings)
    provider = make_provider(FakeGoogle())

    with pytest.raises(ProviderCallError) as raised:
        await provider.prepare(make_context(), request)

    assert raised.value.platform_code == reason
    assert provider.classify_error(raised.value, Stage.PREPARE).error_class is ErrorClass.VALIDATION


@pytest.mark.parametrize(
    ("title", "caption", "hashtags", "reason"),
    [
        (None, "ok", (), "invalidTitle"),
        ("  ", "ok", (), "invalidTitle"),
        ("x" * 101, "ok", (), "invalidTitle"),
        ("a < b", "ok", (), "invalidTitle"),
        ("Fine", "ट" * 1667, (), "invalidDescription"),
        ("Fine", "a > b", (), "invalidDescription"),
        ("Fine", "ok", tuple(f"t{index}" for index in range(61)), "invalidDescription"),
    ],
)
async def test_title_and_description_limits_follow_the_platform_counting_rules(
    title: str | None, caption: str, hashtags: tuple[str, ...], reason: str
) -> None:
    request, _ = make_request()
    request = PublishRequest(
        target_id=TARGET,
        title=title,
        caption=caption,
        hashtags=hashtags,
        video=request.video,
        settings=VALID_SETTINGS,
    )

    with pytest.raises(ProviderCallError) as raised:
        await make_provider(FakeGoogle()).prepare(make_context(), request)

    assert raised.value.platform_code == reason


async def test_a_hundred_characters_of_title_and_five_thousand_bytes_of_description_are_allowed() -> None:
    fake = FakeGoogle()
    fake.on("POST", INIT_URL, empty_reply(200, {"Location": SESSION}))
    request, _ = make_request()
    request = PublishRequest(
        target_id=TARGET,
        title="ट" * 100,
        caption="a" * 5000,
        video=request.video,
        settings=VALID_SETTINGS,
    )

    await make_provider(fake).prepare(make_context(), request)

    assert len(fake.calls("POST")) == 1


async def test_a_video_is_required_and_must_have_a_video_media_type() -> None:
    provider = make_provider(FakeGoogle())
    with pytest.raises(ProviderCallError) as absent:
        await provider.prepare(make_context(), PublishRequest(target_id=TARGET, title="t", settings=VALID_SETTINGS))
    assert absent.value.platform_code == "mediaBodyRequired"

    _, stream = make_request()
    wrong = PublishRequest(
        target_id=TARGET,
        title="t",
        video=MediaSource(content_type="image/png", size_bytes=10, stream=stream),
        settings=VALID_SETTINGS,
    )
    with pytest.raises(ProviderCallError) as typed:
        await provider.prepare(make_context(), wrong)
    assert typed.value.platform_code == "invalidVideoMetadata"


@pytest.mark.parametrize(
    "location",
    [
        None,
        "http://www.googleapis.com/upload/youtube/v3/videos?upload_id=1",
        "https://attacker.example/upload?upload_id=1",
        "https://googleapis.com.attacker.example/upload",
        "https://oauth2.googleapis.com/upload/youtube/v3/videos?upload_id=1",
        "https://storage.googleapis.com/upload/youtube/v3/videos?upload_id=1",
        "https://www.googleapis.com/youtube/v3/videos?upload_id=1",
        "https://www.googleapis.com/upload/storage/v1/b?upload_id=1",
        "https://user@www.googleapis.com/upload/youtube/v3/videos?upload_id=1",
    ],
)
async def test_a_session_location_outside_google_is_refused(location: str | None) -> None:
    fake = FakeGoogle()
    headers = {"Location": location} if location else {}
    fake.on("POST", INIT_URL, empty_reply(200, headers))
    request, _ = make_request()

    with pytest.raises(ProviderCallError):
        await make_provider(fake).prepare(make_context(), request)


async def test_a_failed_session_start_is_classified_from_the_platform_error() -> None:
    fake = FakeGoogle()
    fake.on("POST", INIT_URL, error_reply(403, "quotaExceeded", "The request cannot be completed."))
    provider = make_provider(fake)
    request, _ = make_request()

    with pytest.raises(ProviderCallError) as raised:
        await provider.prepare(make_context(), request)

    classified = provider.classify_error(raised.value, Stage.PREPARE)
    assert (classified.error_class, classified.code) == (ErrorClass.RATE_LIMITED, "quota_exceeded")
    assert classified.retry_after == timedelta(hours=20)


def prepared(request: PublishRequest, **state: JsonValue) -> UploadHandle:
    video = request.video
    assert video is not None
    base: dict[str, JsonValue] = {
        "sessionUri": SESSION,
        "total": video.size_bytes,
        "contentType": video.content_type,
        "privacyStatus": "public",
        "requestedPrivacy": "public",
    }
    return UploadHandle(state={**base, **state})


async def test_a_small_video_is_sent_in_one_request_after_asking_for_the_session_position() -> None:
    fake = FakeGoogle()
    fake.on("PUT", SESSION, empty_reply(308), json_reply(201, video_body(privacy="public")))
    request, stream = make_request(b"v" * 1000)
    sink = RecordingSink()

    done = await make_provider(fake).upload(make_context(), prepared(request), request, sink)

    status_query, data = fake.calls("PUT")
    assert status_query.headers["content-range"] == "bytes */1000"
    assert status_query.headers["content-length"] == "0"
    assert status_query.body == b""
    assert data.headers["content-range"] == "bytes 0-999/1000"
    assert data.headers["content-type"] == "video/mp4"
    assert data.headers["authorization"] == f"Bearer {ACCESS}"
    assert len(data.body) == 1000
    assert stream.offsets == [0]
    assert done.completed
    assert done.bytes_sent == 1000
    assert done.state["videoId"] == "vid-1"
    assert done.state["reportedPrivacy"] == "public"
    assert sink.saved == [done]


async def test_an_upload_that_the_platform_already_completed_is_not_sent_again() -> None:
    fake = FakeGoogle()
    fake.on("PUT", SESSION, json_reply(201, video_body("vid-9")))
    request, stream = make_request()
    sink = RecordingSink()

    done = await make_provider(fake).upload(make_context(), prepared(request), request, sink)

    assert len(fake.calls("PUT")) == 1
    assert stream.offsets == []
    assert done.state["videoId"] == "vid-9"
    assert done.completed


async def test_a_completed_handle_is_returned_untouched() -> None:
    request, _ = make_request()
    handle = completed_handle()

    assert await make_provider(FakeGoogle()).upload(make_context(), handle, request, RecordingSink()) is handle


async def test_an_upload_resumes_from_the_position_the_platform_reports_after_a_mid_upload_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(youtube_module, "CHUNK_SIZE", UNIT)
    data = bytes(range(256)) * ((3 * UNIT + 100) // 256) + b"z" * 100
    request, stream = make_request(data)
    handle = prepared(request)
    sink = RecordingSink()
    first = FakeGoogle()
    first.on(
        "PUT",
        SESSION,
        empty_reply(308),
        empty_reply(308, {"Range": f"bytes=0-{UNIT - 1}"}),
        httpx.ReadTimeout("the connection went away"),
    )
    provider = make_provider(first)

    with pytest.raises(httpx.ReadTimeout) as raised:
        await provider.upload(make_context(), handle, request, sink)

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)
    assert [item.headers["content-range"] for item in first.calls("PUT")] == [
        f"bytes */{len(data)}",
        f"bytes 0-{UNIT - 1}/{len(data)}",
        f"bytes {UNIT}-{2 * UNIT - 1}/{len(data)}",
    ]
    assert [item.bytes_sent for item in sink.saved] == [UNIT]
    assert sink.saved[-1].state["sessionUri"] == SESSION

    second = FakeGoogle()
    second.on(
        "PUT",
        SESSION,
        empty_reply(308, {"Range": f"bytes=0-{2 * UNIT - 1}"}),
        empty_reply(308, {"Range": f"bytes=0-{3 * UNIT - 1}"}),
        json_reply(201, video_body("vid-2")),
    )
    resumed = await make_provider(second).upload(make_context(), sink.saved[-1], request, sink)

    puts = second.calls("PUT")
    assert [item.headers["content-range"] for item in puts] == [
        f"bytes */{len(data)}",
        f"bytes {2 * UNIT}-{3 * UNIT - 1}/{len(data)}",
        f"bytes {3 * UNIT}-{len(data) - 1}/{len(data)}",
    ]
    assert puts[1].body == data[2 * UNIT : 3 * UNIT]
    assert puts[2].body == data[3 * UNIT :]
    assert stream.offsets == [0, 2 * UNIT]
    assert resumed.completed
    assert resumed.state["videoId"] == "vid-2"
    assert [item.bytes_sent for item in sink.saved] == [UNIT, 3 * UNIT, len(data)]


async def test_a_lost_final_response_is_resolved_by_asking_the_session_again() -> None:
    request, _ = make_request(b"v" * 1000)
    handle = prepared(request)
    sink = RecordingSink()
    first = FakeGoogle()
    first.on("PUT", SESSION, empty_reply(308), httpx.ReadTimeout("lost after the last byte"))
    with pytest.raises(httpx.ReadTimeout):
        await make_provider(first).upload(make_context(), handle, request, sink)
    assert sink.saved == []

    second = FakeGoogle()
    second.on("PUT", SESSION, json_reply(200, video_body("vid-3")))
    done = await make_provider(second).upload(make_context(), handle, request, sink)

    assert len(second.calls("PUT")) == 1
    assert done.state["videoId"] == "vid-3"


async def test_a_server_that_stores_less_than_was_sent_gets_the_missing_bytes_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(youtube_module, "CHUNK_SIZE", 2 * UNIT)
    data = b"d" * (4 * UNIT)
    request, stream = make_request(data)
    fake = FakeGoogle()
    fake.on(
        "PUT",
        SESSION,
        empty_reply(308),
        empty_reply(308, {"Range": f"bytes=0-{UNIT - 1}"}),
        empty_reply(308, {"Range": f"bytes=0-{3 * UNIT - 1}"}),
        json_reply(201, video_body()),
    )

    done = await make_provider(fake).upload(make_context(), prepared(request), request, RecordingSink())

    assert [item.headers["content-range"] for item in fake.calls("PUT")] == [
        f"bytes */{4 * UNIT}",
        f"bytes 0-{2 * UNIT - 1}/{4 * UNIT}",
        f"bytes {UNIT}-{3 * UNIT - 1}/{4 * UNIT}",
        f"bytes {3 * UNIT}-{4 * UNIT - 1}/{4 * UNIT}",
    ]
    assert stream.offsets == [0, UNIT]
    assert done.completed


async def test_an_upload_that_makes_no_progress_stops_instead_of_looping() -> None:
    fake = FakeGoogle()
    fake.on("PUT", SESSION, empty_reply(308))
    request, _ = make_request()

    with pytest.raises(ProviderCallError, match="stopped accepting"):
        await make_provider(fake).upload(make_context(), prepared(request), request, RecordingSink())

    assert len(fake.calls("PUT")) == 2


async def test_an_expired_session_is_ambiguous_because_the_video_may_already_exist() -> None:
    fake = FakeGoogle()
    fake.on("PUT", SESSION, empty_reply(404))
    request, _ = make_request()
    provider = make_provider(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(make_context(), prepared(request), request, RecordingSink())

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert (classified.error_class, classified.code, classified.ambiguous) == (
        ErrorClass.TRANSIENT,
        "upload_session_expired",
        True,
    )
    assert len(fake.calls("PUT")) == 1


async def test_server_errors_during_the_upload_are_transient() -> None:
    fake = FakeGoogle()
    fake.on("PUT", SESSION, empty_reply(308), error_reply(503, "backendError"))
    request, _ = make_request()
    provider = make_provider(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(make_context(), prepared(request), request, RecordingSink())

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)


@pytest.mark.parametrize(("declared", "actual", "match"), [(100, 200, "longer"), (100, 50, "shorter")])
async def test_media_that_does_not_match_its_declared_size_is_a_validation_failure(
    declared: int, actual: int, match: str
) -> None:
    fake = FakeGoogle()
    fake.on("PUT", SESSION, empty_reply(308), empty_reply(308, {"Range": f"bytes=0-{actual - 1}"}))
    request, _ = make_request(b"m" * actual, shape=Shape(size=declared))
    provider = make_provider(fake)

    with pytest.raises(ProviderCallError, match=match) as raised:
        await provider.upload(make_context(), prepared(request), request, RecordingSink())

    assert provider.classify_error(raised.value, Stage.UPLOAD).error_class is ErrorClass.VALIDATION


async def test_an_upload_without_its_session_or_with_a_different_size_is_refused() -> None:
    request, _ = make_request()
    provider = make_provider(FakeGoogle())

    with pytest.raises(ProviderCallError):
        await provider.upload(make_context(), UploadHandle(), request, RecordingSink())
    with pytest.raises(ProviderCallError):
        await provider.upload(make_context(), prepared(request, total=5), request, RecordingSink())


@pytest.mark.parametrize("range_header", ["bytes=5-9", "items=0-9", "bytes=0-x"])
async def test_an_unreadable_range_header_is_an_error(range_header: str) -> None:
    fake = FakeGoogle()
    fake.on("PUT", SESSION, empty_reply(308, {"Range": range_header}))
    request, _ = make_request()

    with pytest.raises(ProviderCallError):
        await make_provider(fake).upload(make_context(), prepared(request), request, RecordingSink())


async def test_publishing_returns_the_watch_url_and_the_video_format() -> None:
    result = await make_provider(FakeGoogle()).publish(
        make_context(),
        completed_handle(reportedPrivacy="public"),
        make_request(shape=Shape(duration_ms=60_000, width=1080, height=1920))[0],
    )

    assert result.external_post_id == "vid-1"
    assert result.external_url == "https://www.youtube.com/watch?v=vid-1"
    assert result.state == {"videoId": "vid-1", "format": "short", "warnings": [], "privacyStatus": "public"}


@pytest.mark.parametrize(
    ("duration_ms", "width", "height", "expected"),
    [
        (60_000, 1080, 1920, "short"),
        (60_000, 1080, 1080, "short"),
        (180_000, 720, 1280, "short"),
        (180_001, 720, 1280, "video"),
        (60_000, 1920, 1080, "video"),
        (None, 1080, 1920, "video"),
        (60_000, None, None, "video"),
    ],
)
async def test_a_short_is_vertical_or_square_and_at_most_three_minutes(
    duration_ms: int | None, width: int | None, height: int | None, expected: str
) -> None:
    request, _ = make_request(shape=Shape(duration_ms=duration_ms, width=width, height=height))

    result = await make_provider(FakeGoogle()).publish(make_context(), completed_handle(), request)

    assert result.state["format"] == expected


async def test_publishing_before_the_upload_is_complete_is_refused() -> None:
    request, _ = make_request()
    provider = make_provider(FakeGoogle())

    with pytest.raises(ProviderRejectedError) as unfinished:
        await provider.publish(make_context(), UploadHandle(state={"videoId": "vid-1"}), request)
    with pytest.raises(ProviderRejectedError):
        await provider.publish(make_context(), UploadHandle(completed=True), request)

    assert unfinished.value.code == "youtube_upload_incomplete"


async def test_the_privacy_that_was_forced_or_locked_is_reported_as_a_warning() -> None:
    request, _ = make_request()
    forced = await make_provider(FakeGoogle(), audited=False).publish(
        make_context(),
        completed_handle(privacyStatus="private", requestedPrivacy="public", reportedPrivacy="private"),
        request,
    )
    locked = await make_provider(FakeGoogle()).publish(
        make_context(), completed_handle(privacyStatus="public", reportedPrivacy="private"), request
    )

    assert forced.state["warnings"] == ["privacy_forced_private"]
    assert forced.state["privacyStatus"] == "private"
    assert locked.state["warnings"] == ["privacy_locked_pending_audit"]
    assert locked.state["privacyStatus"] == "private"


def thumbnail_source(content_type: str = "image/png", data: bytes = b"\x89PNG-image") -> MediaSource:
    return MediaSource(content_type=content_type, size_bytes=len(data), stream=MemoryStream(data))


async def test_a_thumbnail_is_uploaded_after_the_video() -> None:
    fake = FakeGoogle()
    fake.on("POST", THUMBNAIL_URL, json_reply(200, {"kind": "youtube#thumbnailSetResponse", "items": []}))
    request, _ = make_request(thumbnail=thumbnail_source())

    result = await make_provider(fake).publish(make_context(), completed_handle(), request)

    call = fake.calls("POST", THUMBNAIL_URL)[0]
    assert call.query == {"videoId": "vid-1"}
    assert call.headers["content-type"] == "image/png"
    assert call.headers["authorization"] == f"Bearer {ACCESS}"
    assert call.body == b"\x89PNG-image"
    assert result.state["warnings"] == []


async def test_a_thumbnail_the_channel_may_not_set_is_a_warning_and_never_a_failure() -> None:
    fake = FakeGoogle()
    fake.on(
        "POST",
        THUMBNAIL_URL,
        json_reply(
            403,
            {
                "error": {
                    "code": 403,
                    "message": "The authenticated user cannot set custom video thumbnails.",
                    "errors": [{"domain": "youtube.thumbnail", "reason": "forbidden", "message": "no"}],
                }
            },
        ),
    )
    request, _ = make_request(thumbnail=thumbnail_source())

    result = await make_provider(fake).publish(make_context(), completed_handle(), request)

    assert result.external_post_id == "vid-1"
    assert result.state["warnings"] == ["thumbnail_not_permitted"]


@pytest.mark.parametrize(
    ("reply", "warning"),
    [
        (error_reply(429, "uploadRateLimitExceeded"), "thumbnail_rate_limited"),
        (error_reply(400, "invalidImage"), "thumbnail_failed"),
        (error_reply(500, "backendError"), "thumbnail_failed"),
        (httpx.ReadTimeout("slow"), "thumbnail_failed"),
    ],
)
async def test_other_thumbnail_failures_are_warnings_too(reply: httpx.Response | Exception, warning: str) -> None:
    fake = FakeGoogle()
    fake.on("POST", THUMBNAIL_URL, reply)
    request, _ = make_request(thumbnail=thumbnail_source())

    result = await make_provider(fake).publish(make_context(), completed_handle(), request)

    assert result.state["warnings"] == [warning]


@pytest.mark.parametrize(
    ("source", "warning"),
    [
        (MediaSource(content_type="image/png", size_bytes=10), "thumbnail_unavailable"),
        (
            MediaSource(content_type="image/png", size_bytes=60 * 1024 * 1024, stream=MemoryStream(b"x")),
            "thumbnail_unavailable",
        ),
        (MediaSource(content_type="image/gif", size_bytes=3, stream=MemoryStream(b"gif")), "thumbnail_unsupported"),
    ],
)
async def test_a_thumbnail_that_cannot_be_sent_is_skipped_with_a_warning(source: MediaSource, warning: str) -> None:
    fake = FakeGoogle()
    request, _ = make_request(thumbnail=source)

    result = await make_provider(fake).publish(make_context(), completed_handle(), request)

    assert fake.requests == []
    assert result.state["warnings"] == [warning]


SUBTITLES = b"1\n00:00:00,000 --> 00:00:02,000\nHello\n"


async def test_captions_need_the_broad_scope_and_are_skipped_with_a_warning_without_it() -> None:
    fake = FakeGoogle()
    request, _ = make_request(subtitles=SUBTITLES)

    result = await make_provider(fake).publish(make_context(), completed_handle(), request)

    assert fake.requests == []
    assert result.state["warnings"] == ["captions_scope_missing"]


async def test_captions_are_uploaded_as_multipart_when_the_scope_was_granted() -> None:
    fake = FakeGoogle()
    fake.on("POST", CAPTIONS_URL, json_reply(200, {"kind": "youtube#caption", "id": "cap-1"}))
    request, _ = make_request(subtitles=SUBTITLES, settings={**VALID_SETTINGS, "caption_language": "hi"})

    result = await make_provider(fake).publish(make_context(scopes=(*SCOPES, FORCE_SSL)), completed_handle(), request)

    call = fake.calls("POST", CAPTIONS_URL)[0]
    assert call.query == {"uploadType": "multipart", "part": "snippet"}
    content_type = call.headers["content-type"]
    assert content_type.startswith("multipart/related; boundary=")
    boundary = content_type.split("boundary=")[1]
    parts = call.body.split(f"--{boundary}".encode())
    metadata = json.loads(parts[1].split(b"\r\n\r\n", 1)[1].rstrip(b"\r\n"))
    assert metadata == {"snippet": {"videoId": "vid-1", "language": "hi", "name": "hi", "isDraft": False}}
    assert SUBTITLES in parts[2]
    assert parts[-1] == b"--\r\n"
    assert result.state["warnings"] == []


@pytest.mark.parametrize(
    ("reply", "warnings"),
    [
        (error_reply(409, "captionExists"), []),
        (error_reply(403, "forbidden"), ["captions_failed"]),
        (error_reply(500, "backendError"), ["captions_failed"]),
        (httpx.ConnectError("refused"), ["captions_failed"]),
    ],
)
async def test_a_caption_failure_is_a_warning_and_an_existing_track_is_fine(
    reply: httpx.Response | Exception, warnings: list[str]
) -> None:
    fake = FakeGoogle()
    fake.on("POST", CAPTIONS_URL, reply)
    request, _ = make_request(subtitles=SUBTITLES)

    result = await make_provider(fake).publish(make_context(scopes=(*SCOPES, FORCE_SSL)), completed_handle(), request)

    assert result.state["warnings"] == warnings


def listing(*videos: dict[str, object]) -> httpx.Response:
    return json_reply(200, {"kind": "youtube#videoListResponse", "items": list(videos)})


def playlist(*video_ids: str) -> httpx.Response:
    return json_reply(
        200,
        {
            "kind": "youtube#playlistItemListResponse",
            "items": [{"snippet": {"resourceId": {"kind": "youtube#video", "videoId": item}}} for item in video_ids],
        },
    )


QUERY = StatusQuery(
    window_start=NOW,
    window_end=NOW + timedelta(minutes=30),
    title="How rainbows form",
    caption="A short explainer about light.",
)


@pytest.mark.parametrize(
    ("body", "state", "detail"),
    [
        (video_body(upload_status="processed"), PostState.PUBLISHED, None),
        (video_body(upload_status="uploaded"), PostState.PUBLISHED, "processing"),
        (
            {**video_body(), "status": {"uploadStatus": "rejected", "rejectionReason": "duplicate"}},
            PostState.FAILED,
            "duplicate",
        ),
        (
            {**video_body(), "status": {"uploadStatus": "failed", "failureReason": "codec"}},
            PostState.FAILED,
            "codec",
        ),
        ({**video_body(), "status": {"uploadStatus": "deleted"}}, PostState.FAILED, "deleted"),
        (
            {**video_body(upload_status="processed"), "processingDetails": {"processingStatus": "failed"}},
            PostState.FAILED,
            "processing_failed",
        ),
    ],
)
async def test_the_status_of_a_known_video_comes_from_videos_list(
    body: dict[str, object], state: PostState, detail: str | None
) -> None:
    fake = FakeGoogle()
    fake.on("GET", VIDEOS_URL, listing(body))

    result = await make_provider(fake).fetch_status(
        make_context(), StatusQuery(window_start=NOW, window_end=NOW, external_post_id="vid-1")
    )

    call = fake.calls("GET")[0]
    assert call.query == {"part": "snippet,status,processingDetails", "id": "vid-1"}
    assert (result.state, result.detail) == (state, detail)
    assert result.external_post_id == "vid-1"
    assert result.external_url == "https://www.youtube.com/watch?v=vid-1"


async def test_a_video_id_kept_in_the_upload_state_is_used_when_no_id_is_given() -> None:
    fake = FakeGoogle()
    fake.on("GET", VIDEOS_URL, listing(video_body(upload_status="processed")))

    result = await make_provider(fake).fetch_status(
        make_context(), StatusQuery(window_start=NOW, window_end=NOW, handle=completed_handle())
    )

    assert result.state is PostState.PUBLISHED
    assert fake.calls("GET")[0].query["id"] == "vid-1"


async def test_a_known_video_that_is_gone_is_not_found() -> None:
    fake = FakeGoogle()
    fake.on("GET", VIDEOS_URL, listing())

    result = await make_provider(fake).fetch_status(
        make_context(), StatusQuery(window_start=NOW, window_end=NOW, external_post_id="vid-1")
    )

    assert result.state is PostState.NOT_FOUND


async def test_an_unknown_outcome_is_found_in_the_uploads_playlist_by_title_and_time() -> None:
    fake = FakeGoogle()
    fake.on("GET", PLAYLIST_ITEMS_URL, playlist("vid-old", "vid-1"))
    older = {**video_body("vid-old", upload_status="processed")}
    older["snippet"] = {"title": "How rainbows form", "description": "x", "publishedAt": "2026-10-01T09:00:00Z"}
    fake.on("GET", VIDEOS_URL, listing(older, video_body("vid-1", upload_status="processed")))

    result = await make_provider(fake).fetch_status(make_context(), QUERY)

    items = fake.calls("GET", PLAYLIST_ITEMS_URL)[0]
    assert items.query == {"part": "snippet", "playlistId": UPLOADS, "maxResults": "50"}
    assert fake.calls("GET", VIDEOS_URL)[0].query["id"] == "vid-old,vid-1"
    assert (result.state, result.external_post_id) == (PostState.PUBLISHED, "vid-1")
    assert all("/search" not in item.url for item in fake.requests)


async def test_the_uploads_playlist_is_looked_up_when_it_is_not_stored() -> None:
    fake = FakeGoogle()
    fake.on("GET", CHANNELS_URL, json_reply(200, CHANNEL_LIST))
    fake.on("GET", PLAYLIST_ITEMS_URL, playlist("vid-1"))
    fake.on("GET", VIDEOS_URL, listing(video_body("vid-1", upload_status="processed")))

    result = await make_provider(fake).fetch_status(make_context(metadata={}), QUERY)

    assert fake.calls("GET", PLAYLIST_ITEMS_URL)[0].query["playlistId"] == UPLOADS
    assert result.state is PostState.PUBLISHED


@pytest.mark.parametrize(
    ("query", "videos", "detail"),
    [
        (QUERY, [], None),
        (
            StatusQuery(
                window_start=NOW + timedelta(hours=2), window_end=NOW + timedelta(hours=3), title="How rainbows form"
            ),
            [video_body("vid-1")],
            None,
        ),
        (
            StatusQuery(window_start=NOW, window_end=NOW + timedelta(minutes=30), title="Another title"),
            [video_body("vid-1")],
            None,
        ),
        (
            StatusQuery(
                window_start=NOW,
                window_end=NOW + timedelta(minutes=30),
                title="How rainbows form",
                caption="Other text",
            ),
            [video_body("vid-1")],
            None,
        ),
        (QUERY, [video_body("vid-1"), video_body("vid-2")], "ambiguous_match"),
    ],
)
async def test_a_search_without_a_single_conclusive_match_is_not_found(
    query: StatusQuery, videos: list[dict[str, object]], detail: str | None
) -> None:
    fake = FakeGoogle()
    fake.on("GET", PLAYLIST_ITEMS_URL, playlist(*(str(item["id"]) for item in videos)))
    fake.on("GET", VIDEOS_URL, listing(*videos))

    result = await make_provider(fake).fetch_status(make_context(), query)

    assert result.state is PostState.NOT_FOUND
    assert result.detail == detail


async def test_a_search_needs_a_title_or_a_caption_to_match() -> None:
    fake = FakeGoogle()

    result = await make_provider(fake).fetch_status(make_context(), StatusQuery(window_start=NOW, window_end=NOW))

    assert (result.state, result.detail) == (PostState.NOT_FOUND, "no_marker")
    assert fake.requests == []


async def test_a_channel_without_an_uploads_playlist_is_not_found() -> None:
    fake = FakeGoogle()
    fake.on("GET", CHANNELS_URL, json_reply(200, {"items": [{"id": CHANNEL_ID}]}))

    result = await make_provider(fake).fetch_status(make_context(metadata={}), QUERY)

    assert (result.state, result.detail) == (PostState.NOT_FOUND, "no_uploads_playlist")


async def test_an_empty_playlist_is_not_found_without_asking_for_videos() -> None:
    fake = FakeGoogle()
    fake.on("GET", PLAYLIST_ITEMS_URL, playlist())

    result = await make_provider(fake).fetch_status(make_context(), QUERY)

    assert result.state is PostState.NOT_FOUND
    assert fake.calls("GET", VIDEOS_URL) == []


CLASSIFICATION = [
    (401, "authError", ErrorClass.AUTH, "unauthorized"),
    (401, "unauthorized", ErrorClass.AUTH, "unauthorized"),
    (401, "expired", ErrorClass.AUTH, "unauthorized"),
    (401, "required", ErrorClass.AUTH, "platform_auth"),
    (400, "invalid_grant", ErrorClass.AUTH, "token_revoked"),
    (403, "forbidden", ErrorClass.AUTH, "permission_denied"),
    (403, "insufficientPermissions", ErrorClass.AUTH, "permission_denied"),
    (403, "insufficientAuthorizedParty", ErrorClass.AUTH, "permission_denied"),
    (403, "insufficientAudience", ErrorClass.AUTH, "permission_denied"),
    (403, "accessNotConfigured", ErrorClass.AUTH, "permission_denied"),
    (403, "accountDeleted", ErrorClass.AUTH, "permission_denied"),
    (403, "accountDisabled", ErrorClass.AUTH, "permission_denied"),
    (403, "accountUnverified", ErrorClass.AUTH, "permission_denied"),
    (403, "forbiddenPrivacySetting", ErrorClass.REJECTED, "privacy_not_allowed"),
    (403, "forbiddenLicenseSetting", ErrorClass.REJECTED, "privacy_not_allowed"),
    (403, "quotaExceeded", ErrorClass.RATE_LIMITED, "quota_exceeded"),
    (403, "dailyLimitExceeded", ErrorClass.RATE_LIMITED, "quota_exceeded"),
    (403, "limitExceeded", ErrorClass.RATE_LIMITED, "quota_exceeded"),
    (403, "servingLimitExceeded", ErrorClass.RATE_LIMITED, "quota_exceeded"),
    (403, "variableTermLimitExceeded", ErrorClass.RATE_LIMITED, "quota_exceeded"),
    (403, "rateLimitExceeded", ErrorClass.RATE_LIMITED, "rate_limit_exceeded"),
    (403, "userRateLimitExceeded", ErrorClass.RATE_LIMITED, "rate_limit_exceeded"),
    (403, "concurrentLimitExceeded", ErrorClass.RATE_LIMITED, "rate_limit_exceeded"),
    (429, "rateLimitExceeded", ErrorClass.RATE_LIMITED, "rate_limit_exceeded"),
    (429, "uploadRateLimitExceeded", ErrorClass.RATE_LIMITED, "rate_limit_exceeded"),
    (429, None, ErrorClass.RATE_LIMITED, "platform_rate_limited"),
    (400, "uploadLimitExceeded", ErrorClass.RATE_LIMITED, "upload_limit_exceeded"),
    (400, "invalidTitle", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalidDescription", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalidTags", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalidCategoryId", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalidPublishAt", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalidVideoMetadata", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalidRecordingDetails", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalidFilename", ErrorClass.VALIDATION, "invalid_request"),
    (400, "defaultLanguageNotSet", ErrorClass.VALIDATION, "invalid_request"),
    (400, "mediaBodyRequired", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalidImage", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalidMetadata", ErrorClass.VALIDATION, "invalid_request"),
    (400, "contentRequired", ErrorClass.VALIDATION, "invalid_request"),
    (400, "nameTooLong", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalidParameter", ErrorClass.VALIDATION, "invalid_request"),
    (400, "badRequest", ErrorClass.VALIDATION, "invalid_request"),
    (400, "required", ErrorClass.VALIDATION, "invalid_request"),
    (400, "parseError", ErrorClass.VALIDATION, "invalid_request"),
    (400, "invalid", ErrorClass.VALIDATION, "invalid_request"),
    (400, None, ErrorClass.VALIDATION, "platform_validation"),
    (409, "captionExists", ErrorClass.VALIDATION, "conflict"),
    (409, "conflict", ErrorClass.VALIDATION, "conflict"),
    (409, "duplicate", ErrorClass.VALIDATION, "conflict"),
    (409, None, ErrorClass.VALIDATION, "conflict"),
    (404, "videoNotFound", ErrorClass.VALIDATION, "not_found"),
    (404, "notFound", ErrorClass.VALIDATION, "not_found"),
    (404, None, ErrorClass.VALIDATION, "not_found"),
    (404, "uploadSessionExpired", ErrorClass.TRANSIENT, "upload_session_expired"),
    (413, "uploadTooLarge", ErrorClass.VALIDATION, "request_too_large"),
    (413, "backendRequestTooLarge", ErrorClass.VALIDATION, "request_too_large"),
    (501, "notImplemented", ErrorClass.VALIDATION, "not_implemented"),
    (500, "internalError", ErrorClass.TRANSIENT, "platform_transient"),
    (502, "backendError", ErrorClass.TRANSIENT, "platform_transient"),
    (503, "backendNotConnected", ErrorClass.TRANSIENT, "platform_transient"),
    (504, "notReady", ErrorClass.TRANSIENT, "platform_transient"),
]


@pytest.mark.parametrize(("status", "reason", "error_class", "code"), CLASSIFICATION)
def test_google_errors_are_classified_by_status_and_reason(
    status: int, reason: str | None, error_class: ErrorClass, code: str
) -> None:
    provider = make_provider(FakeGoogle())

    classified = provider.classify_error(
        ProviderCallError("The platform said no.", status_code=status, platform_code=reason), Stage.PUBLISH
    )

    assert (classified.error_class, classified.code) == (error_class, code)
    assert classified.ambiguous is (error_class is ErrorClass.TRANSIENT)


def test_a_daily_quota_waits_until_midnight_pacific_time() -> None:
    provider = make_provider(FakeGoogle())

    classified = provider.classify_error(
        ProviderCallError("quota", status_code=403, platform_code="quotaExceeded"), Stage.PUBLISH
    )
    daily_cap = provider.classify_error(
        ProviderCallError("cap", status_code=400, platform_code="uploadLimitExceeded"), Stage.PREPARE
    )
    short = provider.classify_error(
        ProviderCallError("slow", status_code=429, platform_code="rateLimitExceeded", retry_after=timedelta(seconds=7)),
        Stage.PUBLISH,
    )

    assert classified.retry_after == timedelta(hours=20)
    assert daily_cap.retry_after == timedelta(hours=20)
    assert short.retry_after == timedelta(seconds=7)


def test_the_quota_wait_follows_the_pacific_clock_across_daylight_saving_changes() -> None:
    provider = make_provider(FakeGoogle())
    provider.clock = FrozenClock(datetime(2026, 11, 1, 8, 0, tzinfo=UTC))

    classified = provider.classify_error(
        ProviderCallError("quota", status_code=403, platform_code="quotaExceeded"), Stage.PUBLISH
    )

    assert classified.retry_after == timedelta(hours=24)


def test_timeouts_and_resets_are_ambiguous_transient_failures() -> None:
    provider = make_provider(FakeGoogle())

    for error in (httpx.ReadTimeout("slow"), httpx.ConnectError("refused"), ConnectionResetError()):
        classified = provider.classify_error(error, Stage.UPLOAD)
        assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)


async def test_error_bodies_that_are_not_json_still_classify_by_status() -> None:
    fake = FakeGoogle()
    fake.on("GET", CHANNELS_URL, httpx.Response(502, content=b"<html>Bad gateway</html>"))
    provider = make_provider(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.validate(make_context())

    assert raised.value.platform_code is None
    assert provider.classify_error(raised.value, Stage.VALIDATE).error_class is ErrorClass.TRANSIENT


async def test_an_unreadable_success_body_is_an_ambiguous_failure() -> None:
    fake = FakeGoogle()
    fake.on("GET", CHANNELS_URL, httpx.Response(200, content=b"not json"))
    provider = make_provider(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.validate(make_context())

    classified = provider.classify_error(raised.value, Stage.VALIDATE)
    assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)


async def test_tokens_never_appear_in_errors_results_checkpoints_or_representations() -> None:
    fake = FakeGoogle()
    fake.on("POST", INIT_URL, empty_reply(200, {"Location": SESSION}))
    fake.on(
        "PUT",
        SESSION,
        empty_reply(308),
        json_reply(
            401,
            {
                "error": {
                    "code": 401,
                    "message": f"Invalid Credentials for Bearer {ACCESS} and refresh_token={REFRESH}",
                    "errors": [{"reason": "authError"}],
                }
            },
        ),
    )
    request, _ = make_request()
    provider = make_provider(fake)
    context = make_context()

    handle = await provider.prepare(context, request)
    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(context, handle, request, RecordingSink())
    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    for secret in (ACCESS, REFRESH):
        assert secret not in str(raised.value)

    secrets = (ACCESS, REFRESH, APP_KEY)
    rendered = " ".join(
        [
            classified.message,
            classified.code,
            repr(classified),
            repr(context.tokens),
            repr(provider.config),
            json.dumps(handle.to_state()),
            json.dumps(completed_handle().to_state()),
        ]
    )
    for secret in secrets:
        assert secret not in rendered
    assert classified.error_class is ErrorClass.AUTH


async def test_published_results_and_identities_carry_no_credentials() -> None:
    fake = FakeGoogle()
    fake.on("POST", EXCHANGE_URL, token_reply())
    fake.on("GET", CHANNELS_URL, json_reply(200, CHANNEL_LIST))
    provider = make_provider(fake)

    connected = await provider.connect(ConnectRequest(scopes=SCOPES, code="c", redirect_uri=REDIRECT))
    result = await provider.publish(make_context(), completed_handle(), make_request()[0])

    identity = connected.accounts[0].identity
    rendered = json.dumps(
        [identity.metadata, identity.handle, identity.display_name, result.state, result.external_url]
    )
    for secret in (ACCESS, REFRESH, APP_KEY):
        assert secret not in rendered
    assert "TokenSet(<redacted>)" in repr(connected.accounts[0].tokens)
