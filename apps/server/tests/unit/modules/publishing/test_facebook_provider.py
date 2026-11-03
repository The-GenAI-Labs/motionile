from dataclasses import replace
from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.graph_http import (
    CLIENT_SECRET,
    NOW,
    REDIRECT_URI,
    SHORT_LIVED_TOKEN,
    GraphScript,
    SavedHandles,
    build,
)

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
from motionile.modules.publishing.providers.facebook import FacebookProvider

PAGE_TOKEN = "EAAB" + "p" * 60
USER_TOKEN = "EAAB" + "u" * 60
TARGET = UUID("01939a5e-0000-7000-8000-0000000000f1")
SCOPES = ("pages_show_list", "pages_read_engagement", "pages_manage_posts")
V = "/v26.0"


def context() -> AccountContext:
    return AccountContext(
        account_id=TARGET,
        external_account_id="page-1",
        tokens=TokenSet(access_token=SecretStr(PAGE_TOKEN)),
        scopes=SCOPES,
    )


SIGNED_VIDEO = MediaSource(
    content_type="video/mp4", size_bytes=1_000, signed_url="https://cdn.motionile.test/media/u/1/v.mp4?sig=a"
)


def video_request(
    *, title: str | None = None, settings: dict[str, JsonValue] | None = None, video: MediaSource = SIGNED_VIDEO
) -> PublishRequest:
    return PublishRequest(
        target_id=TARGET,
        title=title,
        caption="How tides work",
        hashtags=("physics", "#ocean"),
        video=video,
        settings=settings or {},
    )


def login_script(
    script: GraphScript,
    pages: list[dict[str, object]] | None = None,
    permissions: list[dict[str, str]] | None = None,
    *,
    listing: list[dict[str, object]] | None = None,
) -> None:
    script.on(
        "POST",
        f"{V}/oauth/access_token",
        {"access_token": SHORT_LIVED_TOKEN.get_secret_value(), "token_type": "bearer"},
    )
    script.on("POST", f"{V}/oauth/access_token", {"access_token": USER_TOKEN, "expires_in": 5_183_944})
    script.on("GET", f"{V}/me", {"id": "meta-user-9"})
    granted = [{"permission": scope, "status": "granted"} for scope in SCOPES]
    script.on("GET", f"{V}/me/permissions", {"data": permissions if permissions is not None else granted})
    for body in listing or [{"data": pages if pages is not None else [page("page-1")]}]:
        script.on("GET", f"{V}/me/accounts", body)


def page(page_id: str, *, tasks: list[str] | None = None, token: str | None = PAGE_TOKEN) -> dict[str, object]:
    entry: dict[str, object] = {
        "id": page_id,
        "name": f"Page {page_id}",
        "category": "Software",
        "tasks": tasks if tasks is not None else ["CREATE_CONTENT", "ANALYZE"],
        "picture": {"data": {"url": f"https://cdn.example/{page_id}.jpg"}},
    }
    if token is not None:
        entry["access_token"] = token
    return entry


def connect_request(code: str | None = "auth-code#_") -> ConnectRequest:
    return ConnectRequest(scopes=SCOPES, code=code, redirect_uri=REDIRECT_URI)


def test_the_authorization_address_uses_the_pinned_graph_version_and_the_minimal_scopes() -> None:
    provider, _ = build(FacebookProvider, GraphScript())

    url = httpx.URL(
        provider.authorization_url(AuthorizationRequest(state="state-1", redirect_uri=REDIRECT_URI, scopes=SCOPES))
    )

    assert (url.host, url.path) == ("www.facebook.com", "/v26.0/dialog/oauth")
    assert dict(url.params) == {
        "client_id": "app-id",
        "redirect_uri": REDIRECT_URI,
        "state": "state-1",
        "scope": ",".join(SCOPES),
        "response_type": "code",
    }


def test_the_graph_version_can_be_overridden_by_the_configuration() -> None:
    provider, _ = build(FacebookProvider, GraphScript(), api_version="v25.0")

    url = provider.authorization_url(AuthorizationRequest(state="s", redirect_uri=REDIRECT_URI, scopes=SCOPES))

    assert "/v25.0/dialog/oauth" in url


def test_a_login_configuration_replaces_the_scopes_in_the_dialog() -> None:
    provider, _ = build(FacebookProvider, GraphScript())
    provider.config = replace(provider.config, login_config_id="config-77")

    url = httpx.URL(
        provider.authorization_url(AuthorizationRequest(state="s", redirect_uri=REDIRECT_URI, scopes=SCOPES))
    )

    assert url.params["config_id"] == "config-77"
    assert "scope" not in url.params
    assert url.params["response_type"] == "code"


async def test_connecting_upgrades_the_token_and_stores_the_page_token_of_each_publishable_page() -> None:
    script = GraphScript()
    login_script(
        script,
        [page("page-1"), page("page-2", tasks=["ANALYZE"]), page("page-3", token=None), page("page-4", tasks=[])],
    )
    provider, _ = build(FacebookProvider, script)

    result = await provider.connect(connect_request())

    assert [draft.identity.external_id for draft in result.accounts] == ["page-1", "page-4"]
    first = result.accounts[0]
    assert first.identity.display_name == "Page page-1"
    assert first.identity.avatar_url == "https://cdn.example/page-1.jpg"
    assert first.identity.account_type == "page"
    assert first.identity.provider_user_id == "meta-user-9"
    assert first.identity.metadata == {"category": "Software"}
    assert first.tokens.access_token.get_secret_value() == PAGE_TOKEN
    assert first.tokens.expires_at is None
    assert first.tokens.scopes == SCOPES
    exchange = script.calls("POST", f"{V}/oauth/access_token")
    assert exchange[0].form["code"] == "auth-code"
    assert exchange[0].form["redirect_uri"] == REDIRECT_URI
    assert exchange[0].form["client_secret"] == CLIENT_SECRET.get_secret_value()
    assert exchange[1].form["grant_type"] == "fb_exchange_token"
    assert exchange[1].form["fb_exchange_token"] == SHORT_LIVED_TOKEN.get_secret_value()
    assert all(call.query == {} for call in exchange)
    accounts = script.calls("GET", f"{V}/me/accounts")[0]
    assert accounts.headers["authorization"] == f"Bearer {USER_TOKEN}"
    assert "access_token" not in accounts.query
    assert {item.host for item in script.requests} == {"graph.facebook.com"}


async def test_pages_are_listed_across_cursor_pages() -> None:
    script = GraphScript()
    login_script(
        script,
        listing=[
            {"data": [page("page-9")], "paging": {"cursors": {"after": "c1"}, "next": "x"}},
            {"data": [page("page-8")]},
        ],
    )
    provider, _ = build(FacebookProvider, script)

    result = await provider.connect(connect_request())

    assert [draft.identity.external_id for draft in result.accounts] == ["page-9", "page-8"]
    listing = script.calls("GET", f"{V}/me/accounts")
    assert "after" not in listing[0].query
    assert listing[1].query["after"] == "c1"


async def test_connecting_without_a_publishable_page_is_rejected_with_a_clear_code() -> None:
    script = GraphScript()
    login_script(script, [page("page-2", tasks=["ANALYZE"])])
    provider, _ = build(FacebookProvider, script)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(connect_request())

    assert raised.value.code == "facebook_page_required"
    assert "Page" in raised.value.message


async def test_declined_permissions_are_rejected_before_any_page_is_listed() -> None:
    script = GraphScript()
    login_script(
        script,
        permissions=[
            {"permission": "pages_show_list", "status": "granted"},
            {"permission": "pages_manage_posts", "status": "declined"},
        ],
    )
    provider, _ = build(FacebookProvider, script)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(connect_request())

    assert raised.value.code == "permissions_missing"
    assert "pages_manage_posts" in raised.value.message
    assert script.calls("GET", f"{V}/me/accounts") == []


async def test_a_missing_authorization_code_is_a_rejection() -> None:
    provider, _ = build(FacebookProvider, GraphScript())

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(connect_request(code=None))

    assert raised.value.code == "authorization_denied"


async def test_an_exchange_failure_carries_the_graph_error_and_never_the_secret() -> None:
    script = GraphScript()
    script.on(
        "POST",
        f"{V}/oauth/access_token",
        {"error": {"message": "This authorization code has been used.", "type": "OAuthException", "code": 100}},
        status=400,
    )
    provider, _ = build(FacebookProvider, script)

    with pytest.raises(ProviderCallError) as raised:
        await provider.connect(connect_request())

    classified = provider.classify_error(raised.value, Stage.CONNECT)
    assert (classified.error_class, classified.code) == (ErrorClass.VALIDATION, "invalid_parameter")
    assert CLIENT_SECRET.get_secret_value() not in classified.message


async def test_validating_reads_the_page_with_its_own_token_and_refresh_keeps_the_token() -> None:
    script = GraphScript()
    script.on("GET", f"{V}/page-1", {"id": "page-1", "name": "Renamed"})
    provider, _ = build(FacebookProvider, script)

    validated = await provider.validate(context())
    refreshed = await provider.refresh(context())

    assert validated.identity.display_name == "Renamed"
    assert validated.scopes == SCOPES
    assert refreshed.access_token.get_secret_value() == PAGE_TOKEN
    page_read = script.calls("GET", f"{V}/page-1")[0]
    assert page_read.headers["authorization"] == f"Bearer {PAGE_TOKEN}"
    assert "access_token" not in page_read.query


async def test_a_lost_page_role_while_validating_is_classified_as_an_auth_failure() -> None:
    script = GraphScript()
    script.on(
        "GET",
        f"{V}/page-1",
        {
            "error": {
                "message": "Error validating access token",
                "type": "OAuthException",
                "code": 190,
                "error_subcode": 492,
            }
        },
        status=400,
    )
    provider, _ = build(FacebookProvider, script)

    with pytest.raises(ProviderCallError) as raised:
        await provider.refresh(context())

    classified = provider.classify_error(raised.value, Stage.REFRESH)
    assert (classified.error_class, classified.code) == (ErrorClass.AUTH, "page_role_lost")
    assert not classified.ambiguous


def reels_script(script: GraphScript, *polls: dict[str, object]) -> None:
    script.on(
        "POST",
        f"{V}/page-1/video_reels",
        {"video_id": "video-77", "upload_url": "https://rupload.facebook.com/video-upload/video-77"},
    )
    script.on("POST", "/video-upload/video-77", {"success": True})
    script.sequence("GET", f"{V}/video-77", *polls)


def uploading() -> dict[str, object]:
    return {"status": {"video_status": "uploading", "uploading_phase": {"status": "in_progress"}}}


def uploaded() -> dict[str, object]:
    return {"status": {"video_status": "upload_complete", "uploading_phase": {"status": "complete"}}}


async def test_preparing_starts_a_reel_session_and_remembers_its_id() -> None:
    script = GraphScript()
    reels_script(script, uploaded())
    provider, _ = build(FacebookProvider, script)

    handle = await provider.prepare(context(), video_request())

    assert handle.state == {
        "videoId": "video-77",
        "uploadUrl": "https://rupload.facebook.com/video-upload/video-77",
    }
    start = script.calls("POST", f"{V}/page-1/video_reels")[0]
    assert start.form == {"upload_phase": "start", "access_token": PAGE_TOKEN}


async def test_uploading_passes_the_signed_address_and_polls_with_backoff_into_the_checkpoint() -> None:
    script = GraphScript()
    reels_script(script, uploading(), uploading(), uploaded())
    provider, pause = build(FacebookProvider, script)
    sink = SavedHandles()
    handle = await provider.prepare(context(), video_request())

    finished = await provider.upload(context(), handle, video_request(), sink)

    send = script.calls("POST", "/video-upload/video-77")[0]
    assert send.host == "rupload.facebook.com"
    assert send.headers["authorization"] == f"OAuth {PAGE_TOKEN}"
    assert send.headers["file_url"] == "https://cdn.motionile.test/media/u/1/v.mp4?sig=a"
    assert pause.delays == [5.0, 10.0, 15.0]
    assert finished.completed
    assert finished.state["containerStatus"] == "FINISHED"
    assert finished.state["fileSent"] is True
    assert finished.state["polls"] == 3
    assert [item.state.get("containerStatus") for item in sink.saved].count("IN_PROGRESS") == 2
    assert sink.saved[-1] == finished


async def test_a_resumed_upload_does_not_send_the_file_twice() -> None:
    script = GraphScript()
    reels_script(script, uploaded())
    provider, _ = build(FacebookProvider, script)
    resumed = UploadHandle(
        state={"videoId": "video-77", "fileSent": True, "polls": 4, "containerStatus": "IN_PROGRESS"}
    )

    finished = await provider.upload(context(), resumed, video_request(), SavedHandles())

    assert script.calls("POST", "/video-upload/video-77") == []
    assert script.calls("POST", f"{V}/page-1/video_reels") == []
    assert finished.state["polls"] == 5


async def test_a_failed_upload_session_is_replaced_by_a_new_one_on_the_next_attempt() -> None:
    script = GraphScript()
    reels_script(script, uploaded())
    provider, _ = build(FacebookProvider, script)
    failed = UploadHandle(state={"videoId": "video-old", "fileSent": True, "containerStatus": "ERROR"})

    finished = await provider.upload(context(), failed, video_request(), SavedHandles())

    assert finished.state["videoId"] == "video-77"
    assert len(script.calls("POST", f"{V}/page-1/video_reels")) == 1
    assert len(script.calls("POST", "/video-upload/video-77")) == 1


async def test_a_platform_that_cannot_fetch_the_video_fails_the_upload_without_ambiguity() -> None:
    script = GraphScript()
    reels_script(script, {"status": {"video_status": "upload_failed"}})
    provider, _ = build(FacebookProvider, script)
    sink = SavedHandles()
    handle = await provider.prepare(context(), video_request())

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(context(), handle, video_request(), sink)

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert (classified.error_class, classified.code, classified.ambiguous) == (
        ErrorClass.TRANSIENT,
        "media_fetch_failed",
        False,
    )
    assert sink.saved[-1].state["containerStatus"] == "ERROR"


async def test_a_session_that_never_finishes_is_a_retryable_non_ambiguous_wait() -> None:
    script = GraphScript()
    reels_script(script, uploading())
    provider, pause = build(FacebookProvider, script)
    handle = await provider.prepare(context(), video_request())

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(context(), handle, video_request(), SavedHandles())

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert (classified.error_class, classified.code, classified.ambiguous) == (
        ErrorClass.TRANSIENT,
        "media_not_ready",
        False,
    )
    assert classified.retry_after == timedelta(seconds=60)
    assert sum(pause.delays) == 300


async def test_uploading_requires_a_signed_address() -> None:
    provider, _ = build(FacebookProvider, GraphScript())
    request = video_request(video=MediaSource(content_type="video/mp4", size_bytes=10))

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.upload(context(), UploadHandle(state={"videoId": "v"}), request, SavedHandles())

    assert raised.value.code == "signed_url_required"


async def test_publishing_finishes_the_reel_with_the_composed_description_and_returns_its_link() -> None:
    script = GraphScript()
    script.on("POST", f"{V}/page-1/video_reels", {"success": True})
    script.on("GET", f"{V}/video-77", {"permalink_url": "/reel/video-77/", "id": "video-77"})
    provider, _ = build(FacebookProvider, script)

    result = await provider.publish(
        context(),
        UploadHandle(state={"videoId": "video-77"}, completed=True),
        video_request(title="Tides", settings={"is_ai_generated": True}),
    )

    assert result.external_post_id == "video-77"
    assert result.external_url == "https://www.facebook.com/reel/video-77/"
    finish = script.calls("POST", f"{V}/page-1/video_reels")[0]
    assert finish.form == {
        "video_id": "video-77",
        "upload_phase": "finish",
        "video_state": "PUBLISHED",
        "description": "How tides work\n\n#physics #ocean",
        "title": "Tides",
        "is_ai_generated": "true",
        "access_token": PAGE_TOKEN,
    }


async def test_a_missing_permalink_does_not_fail_a_published_reel() -> None:
    script = GraphScript()
    script.on("POST", f"{V}/page-1/video_reels", {"success": True})
    script.on("GET", f"{V}/video-77", {"error": {"message": "x", "code": 100}}, status=400)
    provider, _ = build(FacebookProvider, script)

    result = await provider.publish(context(), UploadHandle(state={"videoId": "video-77"}), video_request())

    assert result.external_url == "https://www.facebook.com/video.php?v=video-77"


async def test_a_finish_that_times_out_is_an_ambiguous_failure_and_is_never_retried_by_the_provider() -> None:
    script = GraphScript()
    script.fail("POST", f"{V}/page-1/video_reels", httpx.ReadTimeout("slow"))
    provider, _ = build(FacebookProvider, script)

    with pytest.raises(httpx.ReadTimeout) as raised:
        await provider.publish(context(), UploadHandle(state={"videoId": "video-77"}), video_request())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.code, classified.ambiguous) == (
        ErrorClass.TRANSIENT,
        "platform_timeout",
        True,
    )
    assert len(script.calls("POST", f"{V}/page-1/video_reels")) == 1


async def test_a_graph_server_error_while_finishing_is_ambiguous_but_a_policy_block_is_not() -> None:
    script = GraphScript()
    script.on("POST", f"{V}/page-1/video_reels", {"error": {"message": "Unknown", "code": 1}}, status=500)
    provider, _ = build(FacebookProvider, script)

    with pytest.raises(ProviderCallError) as unknown:
        await provider.publish(context(), UploadHandle(state={"videoId": "video-77"}), video_request())
    blocked = provider.classify_error(ProviderCallError("blocked", status_code=400, platform_code="368"), Stage.PUBLISH)

    assert provider.classify_error(unknown.value, Stage.PUBLISH).ambiguous
    assert (blocked.error_class, blocked.ambiguous) == (ErrorClass.REJECTED, False)


async def test_a_finish_the_platform_declines_is_a_definite_rejection() -> None:
    script = GraphScript()
    script.on("POST", f"{V}/page-1/video_reels", {"success": False})
    provider, _ = build(FacebookProvider, script)

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(context(), UploadHandle(state={"videoId": "video-77"}), video_request())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.code, classified.ambiguous) == (
        ErrorClass.REJECTED,
        "publish_rejected",
        False,
    )


async def test_publishing_without_an_upload_session_is_rejected() -> None:
    provider, _ = build(FacebookProvider, GraphScript())

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.publish(context(), UploadHandle(), video_request())

    assert raised.value.code == "publish_state_missing"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ({"video_status": "ready", "publishing_phase": {"publish_status": "published"}}, PostState.PUBLISHED),
        ({"video_status": "ready", "publishing_phase": {"publish_status": "error"}}, PostState.FAILED),
        ({"video_status": "expired"}, PostState.FAILED),
        ({"video_status": "processing"}, PostState.PROCESSING),
    ],
)
async def test_the_status_of_a_known_video_decides_the_outcome(status: dict[str, object], expected: PostState) -> None:
    script = GraphScript()
    script.on("GET", f"{V}/video-77", {"status": status})
    provider, _ = build(FacebookProvider, script)
    query = StatusQuery(NOW, NOW + timedelta(hours=1), handle=UploadHandle(state={"videoId": "video-77"}))

    result = await provider.fetch_status(context(), query)

    assert result.state is expected
    assert result.external_post_id == "video-77"


def window_query(caption: str | None = "How tides work") -> StatusQuery:
    return StatusQuery(NOW - timedelta(minutes=5), NOW + timedelta(minutes=30), caption=caption)


async def test_a_post_is_found_by_listing_the_recent_reels_in_the_window_and_matching_the_description() -> None:
    script = GraphScript()
    script.on(
        "GET",
        f"{V}/page-1/video_reels",
        {
            "data": [
                {"id": "reel-1", "description": "Another topic", "updated_time": "2026-11-02T12:05:00+0000"},
                {"id": "reel-old", "description": "How tides work", "updated_time": "2026-11-01T08:00:00+0000"},
                {
                    "id": "reel-2",
                    "description": "How tides work\n\n#physics #ocean",
                    "updated_time": "2026-11-02T12:06:00+0000",
                },
            ]
        },
    )
    provider, _ = build(FacebookProvider, script)

    result = await provider.fetch_status(context(), window_query())

    assert result.state is PostState.PUBLISHED
    assert result.external_post_id == "reel-2"
    assert result.external_url == "https://www.facebook.com/video.php?v=reel-2"
    listing = script.calls("GET", f"{V}/page-1/video_reels")[0]
    assert listing.query["since"] == str(int((NOW - timedelta(minutes=5)).timestamp()))
    assert listing.query["until"] == str(int((NOW + timedelta(minutes=30)).timestamp()))


async def test_no_match_in_the_window_leaves_the_outcome_unknown_to_the_engine() -> None:
    script = GraphScript()
    script.on(
        "GET",
        f"{V}/page-1/video_reels",
        {"data": [{"id": "reel-1", "description": "Unrelated", "updated_time": "2026-11-02T12:05:00+0000"}]},
    )
    provider, _ = build(FacebookProvider, script)

    assert (await provider.fetch_status(context(), window_query())).state is PostState.NOT_FOUND
    assert (await provider.fetch_status(context(), window_query(caption=None))).state is PostState.NOT_FOUND


async def test_a_ready_but_unpublished_video_falls_back_to_the_window_search() -> None:
    script = GraphScript()
    script.on(
        "GET", f"{V}/video-77", {"status": {"video_status": "ready", "publishing_phase": {"publish_status": "draft"}}}
    )
    script.on(
        "GET",
        f"{V}/page-1/video_reels",
        {"data": [{"id": "video-77", "description": "How tides work", "updated_time": "2026-11-02T12:01:00+0000"}]},
    )
    provider, _ = build(FacebookProvider, script)
    query = StatusQuery(
        NOW - timedelta(minutes=5),
        NOW + timedelta(minutes=30),
        caption="How tides work",
        handle=UploadHandle(state={"videoId": "video-77"}),
    )

    result = await provider.fetch_status(context(), query)

    assert result.state is PostState.PUBLISHED


async def test_listing_follows_cursors_up_to_the_page_cap() -> None:
    script = GraphScript()
    script.on(
        "GET",
        f"{V}/page-1/video_reels",
        {"data": [], "paging": {"cursors": {"after": "next-cursor"}, "next": "https://graph.facebook.com/next"}},
    )
    provider, _ = build(FacebookProvider, script)

    result = await provider.fetch_status(context(), window_query())

    assert result.state is PostState.NOT_FOUND
    assert len(script.calls("GET", f"{V}/page-1/video_reels")) == 5


async def test_the_provider_can_only_reach_the_facebook_hosts() -> None:
    provider, _ = build(FacebookProvider, GraphScript())

    assert FacebookProvider.descriptor.allowed_hosts == ("graph.facebook.com", "rupload.facebook.com")
    assert FacebookProvider.descriptor.selects_account
    for url in ("https://graph.threads.com/v1.0/me", "https://www.facebook.com/x", "https://graph.instagram.com/me"):
        with pytest.raises(OutboundRequestBlockedError, match="not allowed for this client"):
            await provider.http.request("GET", url)


async def test_tokens_never_leak_through_errors_or_reprs() -> None:
    script = GraphScript()
    script.on(
        "POST",
        f"{V}/page-1/video_reels",
        {"error": {"message": f"Invalid token {PAGE_TOKEN} for access_token={PAGE_TOKEN}", "code": 190}},
        status=400,
    )
    provider, _ = build(FacebookProvider, script)

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(context(), UploadHandle(state={"videoId": "video-77"}), video_request())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert PAGE_TOKEN not in classified.message
    assert classified.error_class is ErrorClass.AUTH
    assert PAGE_TOKEN not in repr(context().tokens)
