import base64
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
from motionile.modules.publishing.providers.x import XProvider

API = "https://api.x.com/2"
SCOPES = ("tweet.read", "tweet.write", "users.read", "media.write", "offline.access")
SEGMENT = 4_096
VIDEO_BYTES = bytes((index * 13) % 251 for index in range(10_000))
USER_ID = "2244994945"
NEW_REFRESH = "rotated-refresh-value-0987654321"
BASIC = "Basic " + base64.b64encode(f"client-id-1:{CLIENT_VALUE}".encode()).decode()


def build(fake: FakeHttp) -> tuple[XProvider, Sleeps]:
    provider = XProvider(config_for_tests(Platform.X), fake.client(("api.x.com",)))
    provider.clock = fixed_clock()
    provider.segment_bytes = SEGMENT
    sleeps = Sleeps()
    provider.sleep = sleeps
    return provider, sleeps


def account(**overrides: Any) -> AccountContext:
    values: dict[str, Any] = {
        "account_type": "user",
        "handle": "motionile",
        "scopes": SCOPES,
        "refresh_value": REFRESH_VALUE,
    }
    values.update(overrides)
    return context_for_tests(USER_ID, **values)


def video(stream: MemoryStream | None = None, **overrides: Any) -> MediaSource:
    values: dict[str, Any] = {
        "content_type": "video/mp4",
        "size_bytes": len(VIDEO_BYTES),
        "stream": stream or MemoryStream(VIDEO_BYTES),
        "duration_ms": 30_000,
    }
    values.update(overrides)
    return MediaSource(**values)


def request_for(**overrides: Any) -> PublishRequest:
    values: dict[str, Any] = {
        "target_id": TARGET_ID,
        "caption": "How a rainbow forms",
        "hashtags": ("physics", "#optics!"),
        "video": video(),
    }
    values.update(overrides)
    return PublishRequest(**values)


def initialize_reply(media_id: str = "1880000000000000001", expires: int = 86_400) -> httpx.Response:
    return json_reply(200, {"data": {"id": media_id, "media_key": "7_x", "expires_after_secs": expires}})


def finalize_reply(info: dict[str, Any] | None) -> httpx.Response:
    data: dict[str, Any] = {"id": "1880000000000000001", "size": len(VIDEO_BYTES)}
    if info is not None:
        data["processing_info"] = info
    return json_reply(200, {"data": data})


def status_reply(info: dict[str, Any] | None) -> httpx.Response:
    return finalize_reply(info)


def script_upload(fake: FakeHttp, *statuses: httpx.Response, finalize: httpx.Response | None = None) -> None:
    fake.on("POST", f"{API}/media/upload/initialize", initialize_reply())
    fake.on("POST", f"{API}/media/upload/1880000000000000001/append", empty_reply(204))
    fake.on(
        "POST",
        f"{API}/media/upload/1880000000000000001/finalize",
        finalize or finalize_reply({"state": "pending", "check_after_secs": 1}),
    )
    fake.on(
        "GET",
        f"{API}/media/upload?",
        *(
            statuses
            or (
                status_reply({"state": "in_progress", "check_after_secs": 3}),
                status_reply({"state": "succeeded"}),
            )
        ),
    )


def published_handle() -> UploadHandle:
    return UploadHandle(state={"mediaId": "1880000000000000001", "ready": True}, completed=True)


def test_the_provider_registers_with_pkce_a_single_api_host_and_revocation() -> None:
    descriptor = provider_registry.descriptor(Platform.X)

    assert descriptor.allowed_hosts == ("api.x.com",)
    assert descriptor.uses_pkce
    assert descriptor.revocable
    assert not descriptor.selects_account


def test_the_authorization_url_uses_s256_pkce_and_the_five_minimal_scopes() -> None:
    provider, _ = build(FakeHttp())

    url = provider.authorization_url(
        AuthorizationRequest(state="state-1", redirect_uri=REDIRECT_URI, scopes=SCOPES, code_challenge="challenge-1")
    )

    parts = urlsplit(url)
    query = parse_qs(parts.query)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == "https://x.com/i/oauth2/authorize"
    assert query["scope"] == [" ".join(SCOPES)]
    assert query["code_challenge"] == ["challenge-1"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["client_id"] == ["client-id-1"]
    assert query["state"] == ["state-1"]


def test_a_missing_pkce_challenge_is_refused() -> None:
    provider, _ = build(FakeHttp())

    with pytest.raises(ProviderRejectedError):
        provider.authorization_url(AuthorizationRequest(state="s", redirect_uri=REDIRECT_URI, scopes=SCOPES))


def token_reply(**overrides: Any) -> httpx.Response:
    body: dict[str, Any] = {
        "token_type": "bearer",
        "access_token": ACCESS_VALUE,
        "refresh_token": REFRESH_VALUE,
        "expires_in": 7_200,
        "scope": " ".join(SCOPES),
    }
    body.update(overrides)
    return json_reply(200, body)


def connect_request() -> ConnectRequest:
    return ConnectRequest(
        scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI, code_verifier=SecretStr("verifier-1")
    )


async def test_connecting_exchanges_the_code_with_basic_auth_and_reads_the_identity() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth2/token", token_reply())
    fake.on(
        "GET",
        f"{API}/users/me",
        json_reply(
            200,
            {
                "data": {
                    "id": USER_ID,
                    "name": "Motionile",
                    "username": "motionile",
                    "profile_image_url": "https://pbs.twimg.com/a.jpg",
                }
            },
        ),
    )
    provider, _ = build(fake)

    result = await provider.connect(connect_request())

    (draft,) = result.accounts
    assert (draft.identity.external_id, draft.identity.handle, draft.identity.display_name) == (
        USER_ID,
        "motionile",
        "Motionile",
    )
    assert draft.identity.avatar_url == "https://pbs.twimg.com/a.jpg"
    assert draft.tokens.refresh_token is not None
    assert draft.tokens.refresh_token.get_secret_value() == REFRESH_VALUE
    assert draft.tokens.expires_at == NOW + timedelta(hours=2)
    assert draft.tokens.scopes == SCOPES
    exchange = fake.calls("POST", f"{API}/oauth2/token")[0]
    assert exchange.headers["authorization"] == BASIC
    assert exchange.form == {
        "grant_type": "authorization_code",
        "code": "code-1",
        "redirect_uri": REDIRECT_URI,
        "code_verifier": "verifier-1",
        "client_id": "client-id-1",
    }
    me = fake.calls("GET", f"{API}/users/me")[0]
    assert me.query == {"user.fields": "profile_image_url"}
    assert me.headers["authorization"] == f"Bearer {ACCESS_VALUE}"


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"scope": "tweet.read users.read offline.access"}, "x_scopes_missing"),
        ({"refresh_token": None}, "x_refresh_token_missing"),
    ],
)
async def test_connections_missing_a_scope_or_a_refresh_token_are_rejected(
    overrides: dict[str, Any], code: str
) -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth2/token", token_reply(**overrides))
    provider, _ = build(fake)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(connect_request())

    assert raised.value.code == code
    assert fake.calls("GET") == []


async def test_a_connection_without_a_verifier_never_reaches_the_platform() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    with pytest.raises(ProviderRejectedError):
        await provider.connect(ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI))

    assert fake.requests == []


async def test_refreshing_returns_the_rotated_refresh_token_so_it_can_be_persisted() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{API}/oauth2/token",
        token_reply(**{"access_token": "new-access-value-1234567890", "refresh_token": NEW_REFRESH}),
    )
    provider, _ = build(fake)

    refreshed = await provider.refresh(account())

    assert refreshed.access_token.get_secret_value() == "new-access-value-1234567890"
    assert refreshed.refresh_token is not None
    assert refreshed.refresh_token.get_secret_value() == NEW_REFRESH
    assert refreshed.expires_at == NOW + timedelta(hours=2)
    sent = fake.requests[0]
    assert sent.headers["authorization"] == BASIC
    assert sent.form == {"grant_type": "refresh_token", "refresh_token": REFRESH_VALUE, "client_id": "client-id-1"}


async def test_a_refresh_answer_without_a_replacement_token_is_treated_as_a_dead_grant() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth2/token", token_reply(refresh_token=None))
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.refresh(account())

    assert provider.classify_error(raised.value, Stage.REFRESH).error_class is ErrorClass.AUTH


async def test_a_used_up_refresh_token_is_an_auth_failure_that_marks_the_account_for_reconnecting() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{API}/oauth2/token",
        json_reply(400, {"error": "invalid_grant", "error_description": "Value passed for the token was invalid."}),
    )
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.refresh(account())

    classified = provider.classify_error(raised.value, Stage.REFRESH)
    assert classified.error_class is ErrorClass.AUTH
    assert classified.code == "token_revoked"
    assert not classified.ambiguous


async def test_refreshing_without_a_stored_refresh_token_fails_before_any_request() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError):
        await provider.refresh(account(refresh_value=None))

    assert fake.requests == []


async def test_validation_rejects_a_token_that_belongs_to_another_account() -> None:
    fake = FakeHttp()
    fake.on("GET", f"{API}/users/me", json_reply(200, {"data": {"id": "999", "username": "other"}}))
    provider, _ = build(fake)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.validate(account())

    assert raised.value.code == "x_account_changed"


async def test_validation_returns_the_current_identity() -> None:
    fake = FakeHttp()
    fake.on("GET", f"{API}/users/me", json_reply(200, {"data": {"id": USER_ID, "username": "motionile", "name": "M"}}))
    provider, _ = build(fake)

    result = await provider.validate(account())

    assert result.identity.handle == "motionile"
    assert result.scopes == SCOPES


async def test_revoking_sends_the_refresh_token_with_basic_auth() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/oauth2/revoke", json_reply(200, {"revoked": True}))
    provider, _ = build(fake)

    await provider.revoke(account())

    sent = fake.requests[0]
    assert sent.headers["authorization"] == BASIC
    assert sent.form == {"token": REFRESH_VALUE, "client_id": "client-id-1"}


async def test_limits_publish_the_defaults_and_the_cost_of_a_post() -> None:
    provider, _ = build(FakeHttp())

    limits = await provider.limits(account())

    assert limits.max_duration_ms == 20 * 60 * 1000
    assert limits.max_size_bytes == 8_000_000_000
    assert limits.details["maxWeightedLength"] == 280
    assert limits.details["costPerPostUsd"] == 0.015
    assert limits.details["costPerPostWithUrlUsd"] == 0.2
    assert limits.details["durationLimitDependsOnPremium"] is True


@pytest.mark.parametrize(
    ("caption", "hashtags"),
    [
        ("a" * 281, ()),
        ("你" * 141, ()),
        ("\U0001f600" * 141, ()),
        ("a" * 270, ("tooLongTag",)),
        ("a" * 258 + " https://example.com/a", ()),
    ],
)
async def test_text_over_280_weighted_characters_is_refused_before_any_request(
    caption: str, hashtags: tuple[str, ...]
) -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.prepare(account(), request_for(caption=caption, hashtags=hashtags))

    assert provider.classify_error(raised.value, Stage.PREPARE).error_class is ErrorClass.VALIDATION
    assert fake.requests == []


async def test_a_url_counts_as_23_characters_so_a_long_link_still_fits() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/media/upload/initialize", initialize_reply())
    provider, _ = build(fake)
    caption = "a" * 256 + " https://example.com/" + "p" * 300

    handle = await provider.prepare(account(), request_for(caption=caption, hashtags=()))

    assert handle.state["mediaId"] == "1880000000000000001"


@pytest.mark.parametrize(
    "overrides",
    [
        {"content_type": "video/webm"},
        {"size_bytes": 0},
        {"size_bytes": 8_000_000_001},
        {"duration_ms": 100},
        {"stream": None},
    ],
)
async def test_unsupported_videos_are_refused_before_any_request(overrides: dict[str, Any]) -> None:
    fake = FakeHttp()
    provider, _ = build(fake)
    source = MediaSource(
        content_type=overrides.get("content_type", "video/mp4"),
        size_bytes=overrides.get("size_bytes", len(VIDEO_BYTES)),
        stream=overrides["stream"] if "stream" in overrides else MemoryStream(VIDEO_BYTES),
        duration_ms=overrides.get("duration_ms", 30_000),
    )

    with pytest.raises(ProviderCallError):
        await provider.prepare(account(), request_for(video=source))

    assert fake.requests == []


async def test_prepare_initializes_a_tweet_video_upload() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/media/upload/initialize", initialize_reply())
    provider, _ = build(fake)

    handle = await provider.prepare(account(), request_for())

    sent = fake.requests[0]
    assert sent.json() == {
        "media_type": "video/mp4",
        "total_bytes": len(VIDEO_BYTES),
        "media_category": "tweet_video",
    }
    assert sent.headers["authorization"] == f"Bearer {ACCESS_VALUE}"
    assert handle.state["mediaId"] == "1880000000000000001"
    assert handle.state["nextSegment"] == 0
    assert handle.state["segmentBytes"] == SEGMENT
    assert handle.state["expiresAt"] == "2026-11-04T12:00:00Z"


def multipart_parts(request: RecordedRequest) -> tuple[str, bytes]:
    boundary = request.headers["content-type"].split("boundary=")[1].encode()
    pieces = request.body.split(b"--" + boundary)
    index = next(piece for piece in pieces if b'name="segment_index"' in piece).split(b"\r\n\r\n")[1].strip()
    media = next(piece for piece in pieces if b'name="media"' in piece).split(b"\r\n\r\n", 1)[1][:-2]
    return index.decode(), media


async def test_the_video_is_appended_in_numbered_segments_then_finalized_and_polled() -> None:
    fake = FakeHttp()
    script_upload(fake)
    provider, sleeps = build(fake)
    sink = RecordingSink()
    request = request_for()
    handle = await provider.prepare(account(), request)

    done = await provider.upload(account(), handle, request, sink)

    appends = fake.calls("POST", f"{API}/media/upload/1880000000000000001/append")
    parsed = [multipart_parts(append) for append in appends]
    assert [index for index, _ in parsed] == ["0", "1", "2"]
    assert [len(chunk) for _, chunk in parsed] == [SEGMENT, SEGMENT, len(VIDEO_BYTES) - 2 * SEGMENT]
    assert b"".join(chunk for _, chunk in parsed) == VIDEO_BYTES
    assert all(append.headers["content-type"].startswith("multipart/form-data; boundary=") for append in appends)
    assert len(fake.calls("POST", f"{API}/media/upload/1880000000000000001/finalize")) == 1
    assert fake.calls("POST", f"{API}/media/upload/1880000000000000001/finalize")[0].body == b""
    assert sleeps.delays == [3.0]
    assert done.completed
    assert done.state["ready"] is True
    assert [saved.state["nextSegment"] for saved in sink.saved][:3] == [1, 2, 3]
    status = fake.calls("GET", f"{API}/media/upload?")[0]
    assert status.query == {"command": "STATUS", "media_id": "1880000000000000001"}


async def test_an_interrupted_upload_resumes_from_the_first_segment_the_platform_did_not_confirm() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/media/upload/initialize", initialize_reply())

    def append(request: RecordedRequest) -> httpx.Response:
        if multipart_parts(request)[0] == "2":
            raise httpx.ReadTimeout("slow")
        return empty_reply(204)

    fake.on("POST", f"{API}/media/upload/1880000000000000001/append", append)
    provider, _ = build(fake)
    sink = RecordingSink()
    request = request_for()
    handle = await provider.prepare(account(), request)

    with pytest.raises(httpx.ReadTimeout):
        await provider.upload(account(), handle, request, sink)

    checkpoint = sink.saved[-1]
    assert checkpoint.state["nextSegment"] == 2
    assert checkpoint.bytes_sent == 2 * SEGMENT

    resumed = FakeHttp()
    script_upload(resumed)
    second, _ = build(resumed)
    stream = MemoryStream(VIDEO_BYTES)
    done = await second.upload(account(), checkpoint, request_for(video=video(stream)), sink)

    assert [
        multipart_parts(call)[0] for call in resumed.calls("POST", f"{API}/media/upload/1880000000000000001/append")
    ] == ["2"]
    assert stream.offsets == [2 * SEGMENT]
    assert resumed.calls("POST", f"{API}/media/upload/initialize") == []
    assert done.completed


async def test_a_finalize_answer_without_processing_info_means_the_media_is_ready() -> None:
    fake = FakeHttp()
    script_upload(fake, finalize=finalize_reply(None))
    provider, sleeps = build(fake)
    request = request_for()
    handle = await provider.prepare(account(), request)

    done = await provider.upload(account(), handle, request, RecordingSink())

    assert done.state["ready"] is True
    assert fake.calls("GET") == []
    assert sleeps.delays == []


async def test_a_retry_after_an_ambiguous_finalize_checks_the_status_instead_of_finalizing_twice() -> None:
    fake = FakeHttp()
    fake.on("GET", f"{API}/media/upload?", status_reply({"state": "succeeded"}))
    provider, _ = build(fake)
    state = {
        "mediaId": "1880000000000000001",
        "total": len(VIDEO_BYTES),
        "segmentBytes": SEGMENT,
        "nextSegment": 3,
        "expiresAt": "2026-11-04T12:00:00Z",
        "finalizeStarted": True,
        "finalized": False,
        "ready": False,
    }

    done = await provider.upload(account(), UploadHandle(state=state), request_for(), RecordingSink())

    assert fake.calls("POST") == []
    assert done.completed
    assert done.state["finalized"] is True


async def test_a_retry_whose_finalize_never_registered_finalizes_after_the_status_probe_fails() -> None:
    fake = FakeHttp()
    fake.on(
        "GET",
        f"{API}/media/upload?",
        httpx.Response(400, json={"title": "Invalid Request"}),
        status_reply({"state": "succeeded"}),
    )
    fake.on("POST", f"{API}/media/upload/1880000000000000001/finalize", finalize_reply({"state": "pending"}))
    provider, _ = build(fake)
    state = {
        "mediaId": "1880000000000000001",
        "total": len(VIDEO_BYTES),
        "segmentBytes": SEGMENT,
        "nextSegment": 3,
        "expiresAt": "2026-11-04T12:00:00Z",
        "finalizeStarted": True,
        "finalized": False,
        "ready": False,
    }

    done = await provider.upload(account(), UploadHandle(state=state), request_for(), RecordingSink())

    assert len(fake.calls("POST", f"{API}/media/upload/1880000000000000001/finalize")) == 1
    assert done.completed


async def test_media_that_expired_while_the_upload_waited_is_uploaded_again_from_the_start() -> None:
    fake = FakeHttp()
    script_upload(fake)
    provider, _ = build(fake)
    sink = RecordingSink()
    stale = {
        "mediaId": "stale",
        "total": len(VIDEO_BYTES),
        "segmentBytes": SEGMENT,
        "nextSegment": 2,
        "expiresAt": "2026-11-03T11:59:59Z",
        "finalizeStarted": False,
        "finalized": False,
        "ready": False,
    }

    done = await provider.upload(account(), UploadHandle(state=stale), request_for(), sink)

    assert len(fake.calls("POST", f"{API}/media/upload/initialize")) == 1
    assert [
        multipart_parts(call)[0] for call in fake.calls("POST", f"{API}/media/upload/1880000000000000001/append")
    ] == [
        "0",
        "1",
        "2",
    ]
    assert done.state["mediaId"] == "1880000000000000001"


async def test_failed_media_processing_is_a_rejection() -> None:
    fake = FakeHttp()
    script_upload(
        fake,
        status_reply({"state": "failed", "error": {"name": "InvalidMedia", "message": "Unsupported codec"}}),
    )
    provider, _ = build(fake)
    request = request_for()
    handle = await provider.prepare(account(), request)

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(account(), handle, request, RecordingSink())

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert classified.error_class is ErrorClass.REJECTED
    assert classified.code == "media_processing_failed"
    assert "Unsupported codec" in classified.message


async def test_media_that_stays_pending_is_a_transient_failure_with_bounded_polling() -> None:
    fake = FakeHttp()
    script_upload(fake, status_reply({"state": "pending", "check_after_secs": 100}))
    provider, sleeps = build(fake)
    request = request_for()
    handle = await provider.prepare(account(), request)

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(account(), handle, request, RecordingSink())

    assert provider.classify_error(raised.value, Stage.UPLOAD).code == "media_processing_pending"
    assert len(sleeps.delays) == 20
    assert set(sleeps.delays) == {15.0}


async def test_publishing_posts_the_text_with_the_media_id_and_the_ai_disclosure() -> None:
    fake = FakeHttp()
    fake.on(
        "POST",
        f"{API}/tweets",
        json_reply(201, {"data": {"id": "1880000000000000042", "text": "x", "edit_history_post_ids": ["1"]}}),
    )
    provider, _ = build(fake)

    result = await provider.publish(account(), published_handle(), request_for())

    assert result.external_post_id == "1880000000000000042"
    assert result.external_url == "https://x.com/motionile/status/1880000000000000042"
    assert result.state == {"mediaId": "1880000000000000001", "textContainsUrl": False}
    (call,) = fake.calls("POST", f"{API}/tweets")
    assert call.json() == {
        "media": {"media_ids": ["1880000000000000001"]},
        "text": "How a rainbow forms\n\n#physics #optics",
        "made_with_ai": True,
    }
    assert call.headers["authorization"] == f"Bearer {ACCESS_VALUE}"
    assert call.headers["content-type"] == "application/json"


async def test_the_disclosure_and_partnership_flags_follow_the_settings_and_a_url_is_flagged_for_cost() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/tweets", json_reply(201, {"data": {"id": "7", "text": "x"}}))
    provider, _ = build(fake)

    result = await provider.publish(
        account(handle=None),
        published_handle(),
        request_for(
            caption="Read https://example.com/x",
            hashtags=(),
            settings={"made_with_ai": False, "paid_partnership": True},
        ),
    )

    body = fake.requests[0].json()
    assert body["made_with_ai"] is False
    assert body["paid_partnership"] is True
    assert body["text"] == "Read https://example.com/x"
    assert result.external_url == "https://x.com/i/status/7"
    assert result.state["textContainsUrl"] is True


async def test_text_is_normalized_to_nfc_before_it_is_sent() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/tweets", json_reply(201, {"data": {"id": "7"}}))
    provider, _ = build(fake)

    await provider.publish(account(), published_handle(), request_for(caption="café", hashtags=()))

    assert fake.requests[0].json()["text"] == "café"


async def test_publishing_without_a_ready_upload_is_refused() -> None:
    provider, _ = build(FakeHttp())

    with pytest.raises(ProviderRejectedError):
        await provider.publish(
            account(), UploadHandle(state={"mediaId": "1", "ready": False}, completed=True), request_for()
        )


def problem(status: int, kind: str | None, detail: str = "detail", title: str = "Title") -> httpx.Response:
    body: dict[str, Any] = {"title": title, "detail": detail, "status": status}
    if kind is not None:
        body["type"] = f"https://api.x.com/2/problems/{kind}"
    return httpx.Response(status, json=body)


@pytest.mark.parametrize(
    ("reply", "error_class", "ambiguous", "code"),
    [
        (httpx.Response(201, json={"errors": [{"message": "x"}]}), ErrorClass.TRANSIENT, True, "post_id_missing"),
        (httpx.Response(500), ErrorClass.TRANSIENT, True, "platform_transient"),
        (httpx.Response(502), ErrorClass.TRANSIENT, True, "platform_transient"),
        (httpx.Response(503), ErrorClass.TRANSIENT, True, "platform_transient"),
        (httpx.Response(504), ErrorClass.TRANSIENT, True, "platform_transient"),
        (httpx.ReadTimeout("slow"), ErrorClass.TRANSIENT, True, "platform_timeout"),
        (httpx.ConnectError("reset"), ErrorClass.TRANSIENT, True, "platform_unreachable"),
        (problem(401, None, "Unauthorized"), ErrorClass.AUTH, False, "platform_auth"),
        (problem(403, "client-forbidden"), ErrorClass.AUTH, False, "permission_denied"),
        (problem(403, "not-authorized-for-resource"), ErrorClass.AUTH, False, "permission_denied"),
        (
            problem(403, None, "This user is not allowed to post a video longer than 2 minutes."),
            ErrorClass.REJECTED,
            False,
            "video_too_long",
        ),
        (
            problem(403, None, "You are not allowed to create a Tweet with duplicate content."),
            ErrorClass.REJECTED,
            False,
            "duplicate_content",
        ),
        (problem(403, None, "Forbidden"), ErrorClass.REJECTED, False, "platform_rejected"),
        (problem(400, "invalid-request"), ErrorClass.VALIDATION, False, "invalid_request"),
        (problem(404, "resource-not-found"), ErrorClass.VALIDATION, False, "not_found"),
        (problem(429, "usage-capped"), ErrorClass.RATE_LIMITED, False, "usage_capped"),
        (problem(429, "rate-limit-exceeded"), ErrorClass.RATE_LIMITED, False, "rate_limit_exceeded"),
    ],
)
async def test_post_creation_failures_are_classified_and_the_call_is_never_repeated(
    reply: httpx.Response | Exception, error_class: ErrorClass, ambiguous: bool, code: str
) -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/tweets", reply)
    provider, _ = build(fake)

    with pytest.raises(Exception) as raised:  # noqa: PT011
        await provider.publish(account(), published_handle(), request_for())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous, classified.code) == (error_class, ambiguous, code)
    assert len(fake.calls("POST", f"{API}/tweets")) == 1


async def test_rate_limited_posts_wait_until_the_reset_time_reported_by_the_platform() -> None:
    fake = FakeHttp()
    reset = int((NOW + timedelta(minutes=7)).timestamp())
    fake.on(
        "POST",
        f"{API}/tweets",
        httpx.Response(
            429,
            json={"title": "Too Many Requests", "type": "https://api.x.com/2/problems/rate-limit-exceeded"},
            headers={"x-rate-limit-reset": str(reset), "x-rate-limit-remaining": "0"},
        ),
    )
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(account(), published_handle(), request_for())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert classified.error_class is ErrorClass.RATE_LIMITED
    assert classified.retry_after == timedelta(minutes=7)


async def test_a_spend_cap_is_retried_much_later_not_in_the_normal_window() -> None:
    fake = FakeHttp()
    fake.on("POST", f"{API}/tweets", problem(429, "usage-capped"))
    provider, _ = build(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(account(), published_handle(), request_for())

    assert provider.classify_error(raised.value, Stage.PUBLISH).retry_after == timedelta(hours=6)


async def test_a_known_post_is_confirmed_by_its_identifier() -> None:
    fake = FakeHttp()
    fake.on(
        "GET",
        f"{API}/tweets/55",
        json_reply(200, {"data": {"id": "55", "text": "hi"}}),
        httpx.Response(404, json={"title": "Not Found Error"}),
    )
    provider, _ = build(fake)
    query = StatusQuery(window_start=NOW, window_end=NOW, external_post_id="55")

    found = await provider.fetch_status(account(), query)
    missing = await provider.fetch_status(account(), query)

    assert found.state is PostState.PUBLISHED
    assert found.external_url == "https://x.com/motionile/status/55"
    assert missing.state is PostState.NOT_FOUND


def timeline(*texts: str) -> httpx.Response:
    return json_reply(
        200,
        {
            "data": [{"id": str(100 + index), "text": text} for index, text in enumerate(texts)],
            "meta": {"result_count": len(texts)},
        },
    )


def window_query(**overrides: Any) -> StatusQuery:
    values: dict[str, Any] = {
        "window_start": NOW - timedelta(minutes=30),
        "window_end": NOW - timedelta(minutes=20),
        "caption": "How a rainbow forms",
    }
    values.update(overrides)
    return StatusQuery(**values)


async def test_a_lost_post_is_found_in_the_timeline_window_by_its_caption() -> None:
    fake = FakeHttp()
    fake.on(
        "GET",
        f"{API}/users/{USER_ID}/tweets",
        timeline("Something else", "How a rainbow forms\n\n#physics https://t.co/abcdEFG123"),
    )
    provider, _ = build(fake)

    result = await provider.fetch_status(account(), window_query())

    assert result.state is PostState.PUBLISHED
    assert result.external_post_id == "101"
    assert result.external_url == "https://x.com/motionile/status/101"
    query = fake.requests[0].query
    assert query["start_time"] == "2026-11-03T11:28:00Z"
    assert query["end_time"] == "2026-11-03T11:42:00Z"
    assert query["max_results"] == "10"
    assert query["exclude"] == "replies,retweets"


async def test_urls_in_the_caption_are_compared_after_the_platform_shortens_them() -> None:
    fake = FakeHttp()
    fake.on("GET", f"{API}/users/{USER_ID}/tweets", timeline("Read https://t.co/Zz9Yy8Xx7W now"))
    provider, _ = build(fake)

    result = await provider.fetch_status(account(), window_query(caption="Read https://example.com/very/long/path now"))

    assert result.state is PostState.PUBLISHED


async def test_no_match_and_several_matches_leave_the_target_unresolved() -> None:
    fake = FakeHttp()
    fake.on(
        "GET",
        f"{API}/users/{USER_ID}/tweets",
        timeline("Unrelated"),
        timeline("How a rainbow forms", "How a rainbow forms again"),
    )
    provider, _ = build(fake)

    none = await provider.fetch_status(account(), window_query())
    several = await provider.fetch_status(account(), window_query())

    assert none.state is PostState.NOT_FOUND
    assert none.detail is None
    assert several.state is PostState.NOT_FOUND
    assert several.detail == "ambiguous_match"


async def test_the_timeline_window_end_never_reaches_into_the_last_seconds() -> None:
    fake = FakeHttp()
    fake.on("GET", f"{API}/users/{USER_ID}/tweets", timeline())
    provider, _ = build(fake)

    await provider.fetch_status(account(), window_query(window_start=NOW - timedelta(minutes=1), window_end=NOW))

    assert fake.requests[0].query["end_time"] == "2026-11-03T11:59:30Z"


async def test_a_window_that_has_not_opened_yet_makes_no_request() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    result = await provider.fetch_status(account(), window_query(window_start=NOW + timedelta(minutes=1)))

    assert result.state is PostState.NOT_FOUND
    assert fake.requests == []


async def test_a_status_query_without_any_marker_cannot_be_resolved() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    result = await provider.fetch_status(account(), window_query(caption=None))

    assert result.detail == "no_marker"
    assert fake.requests == []


async def test_tokens_stay_out_of_checkpoints_and_error_messages() -> None:
    fake = FakeHttp()
    script_upload(fake)
    provider, _ = build(fake)
    sink = RecordingSink()
    request = request_for()
    handle = await provider.prepare(account(), request)
    await provider.upload(account(), handle, request, sink)

    assert all(ACCESS_VALUE not in repr(saved.to_state()) for saved in sink.saved)
    assert all(REFRESH_VALUE not in repr(saved.to_state()) for saved in sink.saved)

    leaking = FakeHttp()
    leaking.on("POST", f"{API}/tweets", problem(401, None, f"token {ACCESS_VALUE} is not valid"))
    second, _ = build(leaking)
    with pytest.raises(ProviderCallError) as raised:
        await second.publish(account(), published_handle(), request)
    assert ACCESS_VALUE not in second.classify_error(raised.value, Stage.PUBLISH).message


async def test_only_the_api_host_is_reachable() -> None:
    fake = FakeHttp()
    provider, _ = build(fake)

    with pytest.raises(OutboundRequestBlockedError):
        await provider.http.request("GET", "https://x.com/i/oauth2/authorize")

    assert fake.requests == []
