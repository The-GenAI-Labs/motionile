from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.graph_http import NOW, REDIRECT_URI, SHORT_LIVED_TOKEN, GraphScript, SavedHandles, build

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
from motionile.modules.publishing.providers.instagram import InstagramProvider

PAGE_TOKEN = "EAAB" + "g" * 60
USER_TOKEN = "EAAB" + "u" * 60
TARGET = UUID("01939a5e-0000-7000-8000-0000000000f2")
SCOPES = ("instagram_basic", "instagram_content_publish", "pages_show_list", "pages_read_engagement")
V = "/v26.0"
SIGNED_URL = "https://cdn.motionile.test/media/u/1/reel.mp4?sig=abc"
VIDEO = MediaSource(content_type="video/mp4", size_bytes=1_000, signed_url=SIGNED_URL)


def context() -> AccountContext:
    return AccountContext(
        account_id=TARGET,
        external_account_id="ig-100",
        tokens=TokenSet(access_token=SecretStr(PAGE_TOKEN)),
        scopes=SCOPES,
    )


def reel_request(
    *,
    settings: dict[str, JsonValue] | None = None,
    video: MediaSource = VIDEO,
    thumbnail: MediaSource | None = None,
) -> PublishRequest:
    return PublishRequest(
        target_id=TARGET,
        caption="How tides work",
        hashtags=("physics", "#ocean"),
        video=video,
        thumbnail=thumbnail,
        settings=settings or {},
    )


def pages_body(*pages: dict[str, object]) -> dict[str, object]:
    return {"data": list(pages)}


def linked_page(page_id: str, instagram_id: str | None) -> dict[str, object]:
    entry: dict[str, object] = {
        "id": page_id,
        "name": f"Page {page_id}",
        "access_token": PAGE_TOKEN,
        "tasks": ["CREATE_CONTENT"],
    }
    if instagram_id is not None:
        entry["instagram_business_account"] = {
            "id": instagram_id,
            "username": "motionile",
            "name": "Motionile",
            "profile_picture_url": "https://cdn.example/ig.jpg",
        }
    return entry


def login_script(script: GraphScript, accounts: dict[str, object]) -> None:
    script.on("POST", f"{V}/oauth/access_token", {"access_token": SHORT_LIVED_TOKEN.get_secret_value()})
    script.on("POST", f"{V}/oauth/access_token", {"access_token": USER_TOKEN, "expires_in": 5_000_000})
    script.on("GET", f"{V}/me", {"id": "meta-user-9"})
    script.on("GET", f"{V}/me/permissions", {"data": [{"permission": scope, "status": "granted"} for scope in SCOPES]})
    script.on("GET", f"{V}/me/accounts", accounts)


def connect_request() -> ConnectRequest:
    return ConnectRequest(scopes=SCOPES, code="code-1", redirect_uri=REDIRECT_URI)


def test_instagram_uses_the_facebook_login_dialog_with_the_instagram_scopes() -> None:
    provider, _ = build(InstagramProvider, GraphScript())

    url = httpx.URL(
        provider.authorization_url(AuthorizationRequest(state="s-1", redirect_uri=REDIRECT_URI, scopes=SCOPES))
    )

    assert (url.host, url.path) == ("www.facebook.com", "/v26.0/dialog/oauth")
    assert url.params["scope"] == ",".join(SCOPES)
    assert url.params["client_id"] == "app-id"


async def test_connecting_returns_the_professional_account_linked_to_each_page_with_the_page_token() -> None:
    script = GraphScript()
    login_script(script, pages_body(linked_page("page-1", "ig-100"), linked_page("page-2", None)))
    provider, _ = build(InstagramProvider, script)

    result = await provider.connect(connect_request())

    assert len(result.accounts) == 1
    draft = result.accounts[0]
    assert draft.identity.external_id == "ig-100"
    assert draft.identity.handle == "motionile"
    assert draft.identity.display_name == "Motionile"
    assert draft.identity.avatar_url == "https://cdn.example/ig.jpg"
    assert draft.identity.account_type == "professional"
    assert draft.identity.provider_user_id == "meta-user-9"
    assert draft.identity.metadata == {"pageId": "page-1"}
    assert draft.tokens.access_token.get_secret_value() == PAGE_TOKEN
    assert draft.tokens.scopes == SCOPES
    listing = script.calls("GET", f"{V}/me/accounts")[0]
    assert "instagram_business_account{id,username,name,profile_picture_url}" in listing.query["fields"]
    assert {item.host for item in script.requests} == {"graph.facebook.com"}


async def test_every_linked_account_is_offered_for_selection_once() -> None:
    script = GraphScript()
    login_script(script, pages_body(linked_page("page-1", "ig-100"), linked_page("page-3", "ig-300")))
    provider, _ = build(InstagramProvider, script)

    result = await provider.connect(connect_request())

    assert [draft.identity.external_id for draft in result.accounts] == ["ig-100", "ig-300"]
    assert InstagramProvider.descriptor.selects_account


async def test_a_personal_account_or_a_page_without_a_linked_professional_account_is_rejected() -> None:
    script = GraphScript()
    login_script(script, pages_body(linked_page("page-1", None)))
    provider, _ = build(InstagramProvider, script)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(connect_request())

    assert raised.value.code == "instagram_professional_required"
    assert "professional account" in raised.value.message
    assert "Facebook Page" in raised.value.message


async def test_a_user_without_any_page_is_rejected_the_same_way() -> None:
    script = GraphScript()
    login_script(script, pages_body())
    provider, _ = build(InstagramProvider, script)

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.connect(connect_request())

    assert raised.value.code == "instagram_professional_required"


async def test_the_publishing_quota_is_read_live_and_defaults_to_fifty() -> None:
    script = GraphScript()
    script.on(
        "GET",
        f"{V}/ig-100/content_publishing_limit",
        {"data": [{"quota_usage": 7, "config": {"quota_total": 100, "quota_duration": 86400}}]},
    )
    provider, _ = build(InstagramProvider, script)

    limits = await provider.limits(context())

    assert limits.remaining_posts == 93
    assert limits.details == {"quotaUsage": 7, "quotaTotal": 100, "quotaDurationSeconds": 86400}
    assert script.calls("GET", f"{V}/ig-100/content_publishing_limit")[0].query["fields"] == "quota_usage,config"

    empty = GraphScript()
    empty.on("GET", f"{V}/ig-100/content_publishing_limit", {"data": [{"quota_usage": 60}]})
    unreadable, _ = build(InstagramProvider, empty)
    assert (await unreadable.limits(context())).remaining_posts == 0
    bare = GraphScript()
    bare.on("GET", f"{V}/ig-100/content_publishing_limit", {"data": []})
    nothing, _ = build(InstagramProvider, bare)
    assert (await nothing.limits(context())).remaining_posts == 50


async def test_preparing_creates_a_reels_container_with_the_signed_url_caption_and_cover_offset() -> None:
    script = GraphScript()
    script.on("POST", f"{V}/ig-100/media", {"id": "container-1"})
    provider, _ = build(InstagramProvider, script)

    handle = await provider.prepare(
        context(), reel_request(settings={"share_to_feed": False, "thumb_offset_ms": 1500, "is_ai_generated": True})
    )

    assert handle.state == {"containerId": "container-1"}
    sent = script.calls("POST", f"{V}/ig-100/media")[0]
    assert sent.form == {
        "media_type": "REELS",
        "video_url": SIGNED_URL,
        "caption": "How tides work\n\n#physics #ocean",
        "share_to_feed": "false",
        "thumb_offset": "1500",
        "is_ai_generated": "true",
        "access_token": PAGE_TOKEN,
    }


async def test_a_jpeg_cover_wins_over_the_offset() -> None:
    script = GraphScript()
    script.on("POST", f"{V}/ig-100/media", {"id": "container-1"})
    provider, _ = build(InstagramProvider, script)
    cover = MediaSource(content_type="image/jpeg", size_bytes=10, signed_url="https://cdn.motionile.test/cover.jpg?s=1")

    await provider.prepare(context(), reel_request(settings={"thumb_offset_ms": 500}, thumbnail=cover))

    sent = script.calls("POST", f"{V}/ig-100/media")[0]
    assert sent.form["cover_url"] == "https://cdn.motionile.test/cover.jpg?s=1"
    assert "thumb_offset" not in sent.form


@pytest.mark.parametrize(
    ("video", "code"),
    [
        (MediaSource(content_type="video/mp4", size_bytes=1), "signed_url_required"),
        (MediaSource(content_type="video/mp4", size_bytes=1, signed_url="http://cdn.test/a.mp4"), "video_url_invalid"),
        (
            MediaSource(content_type="video/mp4", size_bytes=1, signed_url="https://cdn.test/vidéo.mp4"),
            "video_url_invalid",
        ),
    ],
)
async def test_the_video_address_must_be_a_signed_https_ascii_url(video: MediaSource, code: str) -> None:
    provider, _ = build(InstagramProvider, GraphScript())

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.prepare(context(), reel_request(video=video))

    assert raised.value.code == code


def status_body(status_code: str, status: str = "") -> dict[str, object]:
    return {"id": "container-1", "status_code": status_code, "status": status}


async def test_the_container_poll_backs_off_and_checkpoints_every_state() -> None:
    script = GraphScript()
    script.on("POST", f"{V}/ig-100/media", {"id": "container-1"})
    script.sequence(
        "GET",
        f"{V}/container-1",
        status_body("IN_PROGRESS"),
        status_body("IN_PROGRESS"),
        status_body("FINISHED", "Finished: Media is ready"),
    )
    provider, pause = build(InstagramProvider, script)
    sink = SavedHandles()
    handle = await provider.prepare(context(), reel_request())

    finished = await provider.upload(context(), handle, reel_request(), sink)

    assert pause.delays == [10.0, 20.0, 30.0]
    assert finished.completed
    assert finished.state == {"containerId": "container-1", "containerStatus": "FINISHED", "polls": 3}
    assert [item.state["containerStatus"] for item in sink.saved] == [
        "IN_PROGRESS",
        "IN_PROGRESS",
        "FINISHED",
        "FINISHED",
    ]
    assert script.calls("GET", f"{V}/container-1")[0].query["fields"] == "status_code,status"


async def test_a_resumed_upload_continues_the_poll_count_without_a_new_container() -> None:
    script = GraphScript()
    script.on("GET", f"{V}/container-1", status_body("FINISHED"))
    provider, _ = build(InstagramProvider, script)
    resumed = UploadHandle(state={"containerId": "container-1", "containerStatus": "IN_PROGRESS", "polls": 6})

    finished = await provider.upload(context(), resumed, reel_request(), SavedHandles())

    assert finished.state["polls"] == 7
    assert script.calls("POST", f"{V}/ig-100/media") == []


@pytest.mark.parametrize(
    ("status", "code", "error_class"),
    [
        ("Error: Unsupported video (subcode 2207026)", "unsupported_video_format", ErrorClass.VALIDATION),
        ("Error: could not fetch 2207052", "media_fetch_failed", ErrorClass.TRANSIENT),
        ("Error: something odd", "container_error", ErrorClass.TRANSIENT),
    ],
)
async def test_a_failed_container_is_classified_from_the_subcode_in_its_status(
    status: str, code: str, error_class: ErrorClass
) -> None:
    script = GraphScript()
    script.on("GET", f"{V}/container-1", status_body("ERROR", status))
    provider, _ = build(InstagramProvider, script)
    sink = SavedHandles()

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(context(), UploadHandle(state={"containerId": "container-1"}), reel_request(), sink)

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert (classified.error_class, classified.code, classified.ambiguous) == (error_class, code, False)
    assert sink.saved[-1].state["containerStatus"] == "ERROR"
    assert "containerError" in sink.saved[-1].state


async def test_an_expired_container_is_replaced_by_a_new_one_with_a_fresh_signed_url_on_retry() -> None:
    script = GraphScript()
    script.on("GET", f"{V}/container-old", status_body("EXPIRED"))
    provider, _ = build(InstagramProvider, script)
    sink = SavedHandles()

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(context(), UploadHandle(state={"containerId": "container-old"}), reel_request(), sink)
    assert provider.classify_error(raised.value, Stage.UPLOAD).code == "container_expired"
    expired = sink.saved[-1]
    assert expired.state["containerStatus"] == "EXPIRED"

    script.on("POST", f"{V}/ig-100/media", {"id": "container-new"})
    script.on("GET", f"{V}/container-new", status_body("FINISHED"))
    renewed = await provider.upload(context(), expired, reel_request(), SavedHandles())

    assert renewed.state["containerId"] == "container-new"
    assert len(script.calls("POST", f"{V}/ig-100/media")) == 1


async def test_a_container_still_processing_after_the_poll_budget_is_a_retryable_non_ambiguous_wait() -> None:
    script = GraphScript()
    script.on("GET", f"{V}/container-1", status_body("IN_PROGRESS"))
    provider, pause = build(InstagramProvider, script)

    with pytest.raises(ProviderCallError) as raised:
        await provider.upload(
            context(), UploadHandle(state={"containerId": "container-1"}), reel_request(), SavedHandles()
        )

    classified = provider.classify_error(raised.value, Stage.UPLOAD)
    assert (classified.error_class, classified.code, classified.ambiguous) == (
        ErrorClass.TRANSIENT,
        "media_not_ready",
        False,
    )
    assert sum(pause.delays) == 300


async def test_publishing_posts_the_container_and_reads_the_permalink() -> None:
    script = GraphScript()
    script.on("POST", f"{V}/ig-100/media_publish", {"id": "media-9", "config_issue": "CAPTION_NOT_ATTACHED"})
    script.on("GET", f"{V}/media-9", {"id": "media-9", "permalink": "https://www.instagram.com/reel/abc/"})
    provider, _ = build(InstagramProvider, script)

    result = await provider.publish(
        context(), UploadHandle(state={"containerId": "container-1"}, completed=True), reel_request()
    )

    assert result.external_post_id == "media-9"
    assert result.external_url == "https://www.instagram.com/reel/abc/"
    assert result.state == {"containerId": "container-1", "configIssue": "CAPTION_NOT_ATTACHED"}
    assert script.calls("POST", f"{V}/ig-100/media_publish")[0].form == {
        "creation_id": "container-1",
        "access_token": PAGE_TOKEN,
    }


async def test_a_permalink_failure_does_not_undo_a_published_reel() -> None:
    script = GraphScript()
    script.on("POST", f"{V}/ig-100/media_publish", {"id": "media-9"})
    script.on("GET", f"{V}/media-9", {"error": {"message": "x", "code": 1}}, status=500)
    provider, _ = build(InstagramProvider, script)

    result = await provider.publish(context(), UploadHandle(state={"containerId": "container-1"}), reel_request())

    assert (result.external_post_id, result.external_url) == ("media-9", None)


async def test_publishing_without_a_container_is_rejected() -> None:
    provider, _ = build(InstagramProvider, GraphScript())

    with pytest.raises(ProviderRejectedError) as raised:
        await provider.publish(context(), UploadHandle(), reel_request())

    assert raised.value.code == "publish_state_missing"


async def test_a_publish_timeout_is_ambiguous_and_the_post_call_is_made_exactly_once() -> None:
    script = GraphScript()
    script.fail("POST", f"{V}/ig-100/media_publish", httpx.ReadTimeout("slow"))
    provider, _ = build(InstagramProvider, script)

    with pytest.raises(httpx.ReadTimeout) as raised:
        await provider.publish(context(), UploadHandle(state={"containerId": "container-1"}), reel_request())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)
    assert len(script.calls("POST", f"{V}/ig-100/media_publish")) == 1


def graph_error(code: int, subcode: int) -> dict[str, object]:
    return {"error": {"message": "m", "code": code, "error_subcode": subcode}}


@pytest.mark.parametrize(
    ("body", "status", "error_class", "code", "ambiguous"),
    [
        (graph_error(9007, 2207027), 400, ErrorClass.TRANSIENT, "media_not_ready", False),
        (graph_error(9, 2207042), 400, ErrorClass.RATE_LIMITED, "daily_publish_limit", False),
        (graph_error(4, 2207051), 400, ErrorClass.REJECTED, "flagged_as_spam", False),
        (graph_error(-1, 2207001), 500, ErrorClass.TRANSIENT, "platform_unknown_error", True),
        (graph_error(190, 463), 400, ErrorClass.AUTH, "token_expired", False),
    ],
)
async def test_instagram_publish_errors_are_classified_by_subcode_first(
    body: dict[str, object], status: int, error_class: ErrorClass, code: str, ambiguous: bool
) -> None:
    script = GraphScript()
    script.on("POST", f"{V}/ig-100/media_publish", body, status=status)
    provider, _ = build(InstagramProvider, script)

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(context(), UploadHandle(state={"containerId": "container-1"}), reel_request())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.code, classified.ambiguous) == (error_class, code, ambiguous)


def window_query(handle: UploadHandle | None = None, caption: str | None = "How tides work") -> StatusQuery:
    return StatusQuery(NOW - timedelta(minutes=5), NOW + timedelta(minutes=30), caption=caption, handle=handle)


def media_listing() -> dict[str, object]:
    return {
        "data": [
            {
                "id": "media-1",
                "caption": "Other",
                "permalink": "https://www.instagram.com/reel/x/",
                "timestamp": "2026-11-02T12:04:00+0000",
            },
            {
                "id": "media-2",
                "caption": "How tides work\n\n#physics #ocean",
                "permalink": "https://www.instagram.com/reel/y/",
                "timestamp": "2026-11-02T12:06:00+0000",
            },
            {
                "id": "media-3",
                "caption": "How tides work",
                "permalink": "https://www.instagram.com/reel/z/",
                "timestamp": "2026-10-30T12:06:00+0000",
            },
        ]
    }


async def test_a_published_container_is_resolved_to_its_media_by_the_time_window() -> None:
    script = GraphScript()
    script.on("GET", f"{V}/container-1", status_body("PUBLISHED"))
    script.on("GET", f"{V}/ig-100/media", media_listing())
    provider, _ = build(InstagramProvider, script)

    result = await provider.fetch_status(context(), window_query(UploadHandle(state={"containerId": "container-1"})))

    assert result.state is PostState.PUBLISHED
    assert (result.external_post_id, result.external_url) == ("media-2", "https://www.instagram.com/reel/y/")
    listing = script.calls("GET", f"{V}/ig-100/media")[0]
    assert listing.query["since"] == str(int((NOW - timedelta(minutes=5)).timestamp()))
    assert listing.query["until"] == str(int((NOW + timedelta(minutes=30)).timestamp()))


async def test_a_published_container_without_a_visible_media_is_still_reported_as_published() -> None:
    script = GraphScript()
    script.on("GET", f"{V}/container-1", status_body("PUBLISHED"))
    script.on("GET", f"{V}/ig-100/media", {"data": []})
    provider, _ = build(InstagramProvider, script)

    result = await provider.fetch_status(context(), window_query(UploadHandle(state={"containerId": "container-1"})))

    assert (result.state, result.external_post_id, result.detail) == (PostState.PUBLISHED, None, "media_id_unknown")


@pytest.mark.parametrize(
    ("status_code", "expected"),
    [
        ("IN_PROGRESS", PostState.PROCESSING),
        ("FINISHED", PostState.NOT_FOUND),
        ("ERROR", PostState.FAILED),
        ("EXPIRED", PostState.FAILED),
    ],
)
async def test_other_container_states_never_claim_a_publication(status_code: str, expected: PostState) -> None:
    script = GraphScript()
    script.on("GET", f"{V}/container-1", status_body(status_code))
    provider, _ = build(InstagramProvider, script)

    result = await provider.fetch_status(context(), window_query(UploadHandle(state={"containerId": "container-1"})))

    assert result.state is expected
    assert script.calls("GET", f"{V}/ig-100/media") == []


async def test_without_a_container_the_recent_media_are_searched_and_unmatched_stays_not_found() -> None:
    script = GraphScript()
    script.on("GET", f"{V}/ig-100/media", media_listing())
    provider, _ = build(InstagramProvider, script)

    found = await provider.fetch_status(context(), window_query())
    missing = await provider.fetch_status(context(), window_query(caption="A different explainer"))
    blank = await provider.fetch_status(context(), window_query(caption=None))

    assert found.external_post_id == "media-2"
    assert missing.state is PostState.NOT_FOUND
    assert blank.state is PostState.NOT_FOUND


async def test_a_known_media_id_is_confirmed_with_its_permalink() -> None:
    script = GraphScript()
    script.on("GET", f"{V}/media-9", {"id": "media-9", "permalink": "https://www.instagram.com/reel/abc/"})
    provider, _ = build(InstagramProvider, script)
    query = StatusQuery(NOW, NOW + timedelta(hours=1), external_post_id="media-9")

    result = await provider.fetch_status(context(), query)

    assert (result.state, result.external_url) == (PostState.PUBLISHED, "https://www.instagram.com/reel/abc/")


async def test_validating_reads_the_professional_account_with_the_page_token() -> None:
    script = GraphScript()
    script.on("GET", f"{V}/ig-100", {"id": "ig-100", "username": "motionile", "name": "Motionile"})
    provider, _ = build(InstagramProvider, script)

    validated = await provider.validate(context())
    refreshed = await provider.refresh(context())

    assert validated.identity.handle == "motionile"
    assert refreshed.access_token.get_secret_value() == PAGE_TOKEN
    page_read = script.calls("GET", f"{V}/ig-100")[0]
    assert page_read.headers["authorization"] == f"Bearer {PAGE_TOKEN}"
    assert "access_token" not in page_read.query


async def test_the_provider_can_only_reach_the_graph_host() -> None:
    provider, _ = build(InstagramProvider, GraphScript())

    assert InstagramProvider.descriptor.allowed_hosts == ("graph.facebook.com",)
    for url in ("https://graph.instagram.com/me", "https://rupload.facebook.com/x", "https://api.instagram.com/x"):
        with pytest.raises(OutboundRequestBlockedError, match="not allowed for this client"):
            await provider.http.request("GET", url)
