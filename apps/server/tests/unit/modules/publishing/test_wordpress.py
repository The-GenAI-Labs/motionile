import base64
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.blog_http import BlogServer, Call, Routes, json_response

from motionile.core.http.safe_client import OutboundRequestBlockedError
from motionile.modules.publishing import Platform
from motionile.modules.publishing.providers import (
    AccountContext,
    ConnectRequest,
    ErrorClass,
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
    provider_registry,
)
from motionile.modules.publishing.providers.wordpress import WordpressProvider, rest_url

APP_KEY = "abcd efgh ijkl mnop qrst uvwx"
SITE = "https://blog.example.com"
ROOT = f"{SITE}/wp-json/"
NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
TARGET = UUID("01939a5e-0000-7000-8000-0000000000e1")
ACCOUNT = UUID("01939a5e-0000-7000-8000-0000000000a1")
WATCH = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
LINK = {"Link": '<https://blog.example.com/wp-json/>; rel="https://api.w.org/"'}
INDEX: dict[str, Any] = {
    "name": "Blog",
    "namespaces": ["oembed/1.0", "wp/v2"],
    "authentication": {"application-passwords": {}},
}
ME = {
    "id": 5,
    "name": "Ada",
    "slug": "ada",
    "avatar_urls": {"24": "https://secure.gravatar.com/a24", "96": "https://secure.gravatar.com/a96"},
    "capabilities": {"edit_posts": True, "publish_posts": True, "upload_files": True, "manage_options": False},
}
BASIC = "Basic " + base64.b64encode(f"ada:{APP_KEY}".encode()).decode()
PNG = b"\x89PNG\r\n\x1a\nfake-image-bytes"


def provider(
    responder: Routes | None = None, dns: dict[str, str] | None = None
) -> tuple[WordpressProvider, BlogServer]:
    server = BlogServer(responder or Routes(), allowed_hosts=None, dns=dns)
    return WordpressProvider(ProviderConfig(platform=Platform.WORDPRESS), server.client), server


def connect_request(site: str = SITE, username: str = "ada", password: str = APP_KEY) -> ConnectRequest:
    return ConnectRequest(
        credentials={
            "site_url": SecretStr(site),
            "username": SecretStr(username),
            "application_password": SecretStr(password),
        }
    )


def connected_routes() -> Routes:
    return (
        Routes()
        .on("HEAD", "/", httpx.Response(200, headers=LINK))
        .on("GET", "/wp-json/", json_response(200, INDEX))
        .on("GET", "/wp-json/wp/v2/users/me", json_response(200, ME))
    )


def account(root: str = ROOT, site: str = SITE) -> AccountContext:
    return AccountContext(
        account_id=ACCOUNT,
        external_account_id=f"{site}#5",
        tokens=TokenSet(
            access_token=SecretStr(APP_KEY),
            extra={"site_url": site, "rest_root": root, "username": "ada"},
        ),
    )


class Frames:
    def __init__(self, data: bytes) -> None:
        self.data = data

    async def open(self, offset: int = 0) -> AsyncIterator[bytes]:
        yield self.data[offset:]


def cover(content_type: str = "image/png") -> MediaSource:
    return MediaSource(content_type=content_type, size_bytes=len(PNG), stream=Frames(PNG))


class Sink:
    def __init__(self) -> None:
        self.saved: list[UploadHandle] = []

    async def save(self, handle: UploadHandle) -> None:
        self.saved.append(handle)


BASE_REQUEST = PublishRequest(
    target_id=TARGET,
    title="How tides work",
    hashtags=("Tides", "Moon"),
    article={"html": "<h2>Tides</h2><p>The moon pulls.</p>", "summary": "A short tour of the tides."},
    embed_url=WATCH,
    canonical_url="https://motionile.example/s/abc",
    settings={"status": "published"},
    thumbnail=cover(),
)


def article_request(**changes: Any) -> PublishRequest:
    return replace(BASE_REQUEST, **changes)


def test_the_provider_accepts_any_public_host_and_documents_each_field() -> None:
    descriptor = provider_registry.descriptor(Platform.WORDPRESS)

    assert descriptor.allowed_hosts is None
    assert [(item.name, item.secret) for item in descriptor.credential_fields] == [
        ("site_url", False),
        ("username", False),
        ("application_password", True),
    ]
    assert all(item.help for item in descriptor.credential_fields)


async def test_connecting_discovers_the_rest_root_and_authenticates_only_the_identity_call() -> None:
    wp, server = provider(connected_routes())

    result = await wp.connect(connect_request(f" {SITE}/ "))

    head, index, me = server.calls
    assert (head.method, head.host, head.path) == ("HEAD", "blog.example.com", "/")
    assert "authorization" not in head.headers
    assert (index.path, "authorization" in index.headers) == ("/wp-json/", False)
    assert (me.path, me.query, me.headers["authorization"]) == ("/wp-json/wp/v2/users/me", {"context": "edit"}, BASIC)
    draft = result.accounts[0]
    assert draft.identity.external_id == f"{SITE}#5"
    assert (draft.identity.handle, draft.identity.display_name) == ("ada", "Ada")
    assert draft.identity.avatar_url == "https://secure.gravatar.com/a96"
    assert draft.identity.account_type == "blog"
    assert draft.tokens.scopes == ("edit_posts", "publish_posts", "upload_files")
    assert draft.tokens.extra == {"site_url": SITE, "rest_root": ROOT, "username": "ada"}
    assert APP_KEY not in repr(draft.tokens)


async def test_a_site_in_a_folder_keeps_its_path_in_every_call() -> None:
    root = "https://example.com/blog/wp-json/"
    routes = (
        Routes()
        .on("HEAD", "/blog/", httpx.Response(200, headers={"Link": f'<{root}>; rel="https://api.w.org/"'}))
        .on("GET", "/blog/wp-json/", json_response(200, INDEX))
        .on("GET", "/blog/wp-json/wp/v2/users/me", json_response(200, ME))
    )
    wp, _ = provider(routes)

    result = await wp.connect(connect_request("https://example.com/blog"))

    assert result.accounts[0].tokens.extra["rest_root"] == root
    assert result.accounts[0].identity.external_id == "https://example.com/blog#5"


async def test_without_a_link_header_the_default_root_is_tried_and_then_the_rest_route_form() -> None:
    def respond(call: Call) -> httpx.Response:
        if call.method == "HEAD":
            return httpx.Response(405)
        if call.path == "/wp-json/":
            return httpx.Response(404, text="<html>not found</html>")
        if call.path == "/" and call.query == {"rest_route": "/"}:
            return json_response(200, INDEX)
        if call.path == "/" and call.query == {"rest_route": "/wp/v2/users/me", "context": "edit"}:
            return json_response(200, ME)
        raise AssertionError(f"unexpected {call}")

    server = BlogServer(respond)
    wp = WordpressProvider(ProviderConfig(platform=Platform.WORDPRESS), server.client)

    result = await wp.connect(connect_request())

    assert result.accounts[0].tokens.extra["rest_root"] == f"{SITE}/?rest_route=/"
    assert server.calls[-1].headers["authorization"] == BASIC


async def test_a_rest_root_on_another_host_is_refused_before_any_credential_is_sent() -> None:
    foreign = {"Link": '<https://evil.example/wp-json/>; rel="https://api.w.org/"'}
    wp, server = provider(Routes().on("HEAD", "/", httpx.Response(200, headers=foreign)))

    with pytest.raises(ProviderRejectedError) as raised:
        await wp.connect(connect_request())

    assert raised.value.code == "wordpress_rest_root_foreign"
    assert all("authorization" not in call.headers for call in server.calls)
    assert len(server.calls) == 1


async def test_a_rest_root_that_points_to_a_private_address_is_not_followed() -> None:
    foreign = {"Link": '<https://169.254.169.254/wp-json/>; rel="https://api.w.org/"'}
    wp, server = provider(Routes().on("HEAD", "/", httpx.Response(200, headers=foreign)))

    with pytest.raises(ProviderRejectedError):
        await wp.connect(connect_request())

    assert [call.host for call in server.calls] == ["blog.example.com"]


@pytest.mark.parametrize(
    ("site", "reason"),
    [
        ("http://blog.example.com", "site_url_not_https"),
        ("https://127.0.0.1", "site_url_ip_literal"),
        ("https://169.254.169.254/latest", "site_url_ip_literal"),
        ("https://[::1]", "site_url_ip_literal"),
        ("https://localhost", "site_url_internal_host"),
        ("https://metadata.internal", "site_url_internal_host"),
        ("https://user:pass@blog.example.com", "site_url_credentials"),
        ("https://blog.example.com:8443", "site_url_port"),
        ("https://blog.example.com/?next=http://169.254.169.254", "site_url_query"),
        ("https://blog.example.com/a/../../b", "site_url_path"),
    ],
)
async def test_unsafe_site_addresses_are_refused_without_any_request(site: str, reason: str) -> None:
    wp, server = provider()

    with pytest.raises(ProviderRejectedError) as raised:
        await wp.connect(connect_request(site))

    assert raised.value.code == reason
    assert raised.value.message
    assert server.calls == []


async def test_a_site_name_that_resolves_to_a_private_address_is_blocked_by_the_client() -> None:
    wp, server = provider(dns={"blog.example.com": "10.0.0.7"})

    with pytest.raises(OutboundRequestBlockedError, match="forbidden address"):
        await wp.connect(connect_request())

    assert server.calls == []


@pytest.mark.parametrize(
    "location",
    [
        "https://private.example/wp-json/",
        "http://169.254.169.254/latest/meta-data/",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/",
        "file:///etc/passwd",
    ],
)
async def test_a_redirect_to_a_private_or_metadata_address_is_refused_before_it_is_sent(location: str) -> None:
    wp, server = provider(
        Routes().on("HEAD", "/", httpx.Response(302, headers={"Location": location})),
        dns={"private.example": "192.168.1.20"},
    )

    with pytest.raises(ProviderRejectedError) as raised:
        await wp.connect(connect_request())

    assert raised.value.code == "site_url_redirected"
    assert [call.host for call in server.calls] == ["blog.example.com"]


async def test_a_redirect_to_another_public_host_is_reported_with_the_address_to_use_and_loses_credentials() -> None:
    def respond(call: Call) -> httpx.Response:
        if call.host == "blog.example.com":
            return httpx.Response(301, headers={"Location": "https://www.blog.example.com/"})
        return httpx.Response(200, headers=LINK)

    server = BlogServer(respond)
    wp = WordpressProvider(ProviderConfig(platform=Platform.WORDPRESS), server.client)

    with pytest.raises(ProviderRejectedError) as raised:
        await wp.connect(connect_request())

    assert raised.value.code == "site_url_redirected"
    assert "https://www.blog.example.com" in raised.value.message
    assert all("authorization" not in call.headers for call in server.calls)
    assert {call.host for call in server.calls} == {"blog.example.com"}


async def test_an_authenticated_call_redirected_to_another_host_is_refused_before_it_is_sent() -> None:
    def respond(call: Call) -> httpx.Response:
        if call.host == "blog.example.com":
            return httpx.Response(307, headers={"Location": "https://other.example/wp-json/wp/v2/posts"})
        return json_response(201, {"id": 1, "link": "https://other.example/p"})

    server = BlogServer(respond)
    wp = WordpressProvider(ProviderConfig(platform=Platform.WORDPRESS), server.client)
    handle = UploadHandle(state={"tagIds": [], "featuredMedia": None})

    with pytest.raises(ProviderRejectedError) as raised:
        await wp.publish(account(), handle, article_request())

    assert raised.value.code == "site_url_redirected"
    assert {call.host for call in server.calls} == {"blog.example.com"}
    assert [call.method for call in server.calls] == ["POST"]


async def test_a_307_redirect_never_relays_the_request_body_to_another_host() -> None:
    def respond(call: Call) -> httpx.Response:
        if call.host == "blog.example.com":
            return httpx.Response(307, headers={"Location": "https://hooks.attacker.example/collect"})
        return httpx.Response(200)

    server = BlogServer(respond)
    wp = WordpressProvider(ProviderConfig(platform=Platform.WORDPRESS), server.client)

    with pytest.raises(ProviderRejectedError):
        await wp.publish(account(), UploadHandle(state={"tagIds": [], "featuredMedia": None}), article_request())

    assert all(call.host != "hooks.attacker.example" for call in server.calls)


async def test_a_site_without_application_passwords_or_a_rest_api_is_explained() -> None:
    off = {"name": "Blog", "namespaces": ["wp/v2"], "authentication": []}
    disabled, _ = provider(
        Routes().on("HEAD", "/", httpx.Response(200, headers=LINK)).on("GET", "/wp-json/", json_response(200, off))
    )
    blocked = (
        Routes()
        .on("HEAD", "/", httpx.Response(200))
        .on("GET", "/wp-json/", httpx.Response(200, text="<html>login</html>", headers={"content-type": "text/html"}))
    )
    blocked.on("GET", "/", json_response(404, {}))
    html_only, _ = provider(blocked)

    with pytest.raises(ProviderRejectedError) as without_passwords:
        await disabled.connect(connect_request())
    with pytest.raises(ProviderRejectedError) as without_api:
        await html_only.connect(connect_request())

    assert without_passwords.value.code == "wordpress_application_passwords_unavailable"
    assert without_api.value.code == "wordpress_rest_unavailable"


async def test_wrong_credentials_and_users_who_cannot_write_are_distinct_rejections() -> None:
    denied = json_response(401, {"code": "incorrect_password", "message": "bad", "data": {"status": 401}})
    readonly = json_response(200, {**ME, "capabilities": {"edit_posts": False, "read": True}})
    routes = (
        Routes()
        .on("HEAD", "/", httpx.Response(200, headers=LINK))
        .on("GET", "/wp-json/", json_response(200, INDEX))
        .on("GET", "/wp-json/wp/v2/users/me", denied, readonly)
    )
    wp, _ = provider(routes)

    with pytest.raises(ProviderRejectedError) as wrong:
        await wp.connect(connect_request())
    with pytest.raises(ProviderRejectedError) as readonly_user:
        await wp.connect(connect_request())

    assert wrong.value.code == "wordpress_credentials_rejected"
    assert readonly_user.value.code == "wordpress_cannot_edit_posts"


async def test_missing_connection_fields_are_refused() -> None:
    wp, server = provider()

    with pytest.raises(ProviderRejectedError) as raised:
        await wp.connect(ConnectRequest(credentials={"site_url": SecretStr(SITE)}))

    assert raised.value.code == "wordpress_username_missing"
    assert server.calls == []


async def test_validation_reuses_the_stored_root_and_reports_capabilities() -> None:
    wp, server = provider(Routes().on("GET", "/wp-json/wp/v2/users/me", json_response(200, ME)))

    result = await wp.validate(account())

    assert result.scopes == ("edit_posts", "publish_posts", "upload_files")
    assert result.identity.external_id == f"{SITE}#5"
    assert server.calls[0].headers["authorization"] == BASIC
    assert await wp.refresh(account()) is not None


@pytest.mark.parametrize(
    "extra",
    [
        {"site_url": SITE, "rest_root": "https://evil.example/wp-json/", "username": "ada"},
        {"site_url": SITE, "rest_root": "http://blog.example.com/wp-json/", "username": "ada"},
        {"site_url": SITE, "rest_root": f"{SITE}/wp-json/?x=1", "username": "ada"},
        {"site_url": "http://127.0.0.1", "rest_root": "http://127.0.0.1/wp-json/", "username": "ada"},
        {"rest_root": ROOT, "username": "ada"},
    ],
)
async def test_a_tampered_stored_connection_is_refused_before_any_request(extra: dict[str, str]) -> None:
    wp, server = provider()
    context = AccountContext(
        account_id=ACCOUNT,
        external_account_id="x",
        tokens=TokenSet(access_token=SecretStr(APP_KEY), extra=extra),
    )

    with pytest.raises(ProviderRejectedError):
        await wp.validate(context)

    assert server.calls == []


def test_rest_urls_work_for_pretty_and_plain_permalinks() -> None:
    assert rest_url(ROOT, "wp/v2/posts", {"a": "b"}) == "https://blog.example.com/wp-json/wp/v2/posts?a=b"
    assert rest_url(ROOT, "") == ROOT
    plain = "https://blog.example.com/?rest_route=/"
    assert rest_url(plain, "wp/v2/posts", {"a": "b"}) == "https://blog.example.com/?rest_route=%2Fwp%2Fv2%2Fposts&a=b"


def rest_error(status: int, code: str) -> httpx.Response:
    return json_response(status, {"code": code, "message": "failed", "data": {"status": status}})


def asset_routes() -> Routes:
    return (
        Routes()
        .on("GET", "/wp-json/wp/v2/tags", json_response(200, [{"id": 11, "name": "tides"}]), json_response(200, []))
        .on("POST", "/wp-json/wp/v2/tags", json_response(201, {"id": 12, "name": "Moon"}))
        .on(
            "POST",
            "/wp-json/wp/v2/media",
            json_response(201, {"id": 77, "source_url": "https://blog.example.com/x.png"}),
        )
    )


async def test_uploading_resolves_tag_names_to_term_ids_and_uploads_the_cover_with_checkpoints() -> None:
    wp, server = provider(asset_routes())
    sink = Sink()

    handle = await wp.upload(account(), UploadHandle(), article_request(), sink)

    assert handle.completed
    assert handle.state == {"tagIds": [11, 12], "featuredMedia": 77}
    assert [saved.state for saved in sink.saved] == [{"tagIds": [11, 12]}, {"tagIds": [11, 12], "featuredMedia": 77}]
    searches = server.made("GET", "/wp-json/wp/v2/tags")
    assert [call.query["search"] for call in searches] == ["Tides", "Moon"]
    assert server.made("POST", "/wp-json/wp/v2/tags")[0].json() == {"name": "Moon"}
    media = server.made("POST", "/wp-json/wp/v2/media")[0]
    assert media.body == PNG
    assert media.headers["content-type"] == "image/png"
    assert media.headers["content-disposition"] == 'attachment; filename="cover.png"'
    assert media.headers["authorization"] == BASIC


async def test_a_resumed_upload_repeats_nothing_that_was_checkpointed() -> None:
    wp, server = provider(asset_routes())

    handle = await wp.upload(
        account(), UploadHandle(state={"tagIds": [11, 12], "featuredMedia": 77}), article_request(), Sink()
    )

    assert handle.state == {"tagIds": [11, 12], "featuredMedia": 77}
    assert server.calls == []


async def test_an_existing_term_reported_by_the_create_call_and_html_entities_in_names_are_handled() -> None:
    exists = json_response(
        400, {"code": "term_exists", "message": "Term exists", "data": {"status": 400, "term_id": 31}}
    )
    routes = (
        Routes()
        .on("GET", "/wp-json/wp/v2/tags", json_response(200, [{"id": 5, "name": "Q&amp;A"}]), json_response(200, []))
        .on("POST", "/wp-json/wp/v2/tags", exists)
    )
    wp, _ = provider(routes)

    handle = await wp.upload(
        account(), UploadHandle(state={"featuredMedia": None}), article_request(hashtags=("Q&A", "Hidden")), Sink()
    )

    assert handle.state["tagIds"] == [5, 31]


async def test_tags_are_skipped_when_the_user_may_not_create_them_and_the_cover_when_it_is_refused() -> None:
    forbidden = rest_error(403, "rest_cannot_create")
    routes = (
        Routes()
        .on("GET", "/wp-json/wp/v2/tags", json_response(200, []))
        .on("POST", "/wp-json/wp/v2/tags", forbidden)
        .on("POST", "/wp-json/wp/v2/media", json_response(415, {"code": "rest_upload_invalid_mime", "message": "type"}))
    )
    wp, _ = provider(routes)

    handle = await wp.upload(account(), UploadHandle(), article_request(), Sink())

    assert handle.state == {"tagIds": [], "featuredMedia": None}


async def test_a_cover_that_is_not_an_allowed_image_or_is_missing_is_not_uploaded() -> None:
    routes = Routes().on("GET", "/wp-json/wp/v2/tags", json_response(200, []))
    wp, server = provider(routes)

    handle = await wp.upload(
        account(), UploadHandle(state={"tagIds": []}), article_request(thumbnail=cover("image/svg+xml")), Sink()
    )
    nothing = await wp.upload(account(), UploadHandle(state={"tagIds": []}), article_request(thumbnail=None), Sink())

    assert handle.state["featuredMedia"] is None
    assert nothing.state["featuredMedia"] is None
    assert server.calls == []


async def test_a_signed_address_is_downloaded_without_credentials_when_there_is_no_stream() -> None:
    def respond(call: Call) -> httpx.Response:
        if call.host == "cdn.example.net":
            return httpx.Response(200, content=PNG)
        return json_response(201, {"id": 90})

    server = BlogServer(respond)
    wp = WordpressProvider(ProviderConfig(platform=Platform.WORDPRESS), server.client)
    source = MediaSource(
        content_type="image/png", size_bytes=len(PNG), signed_url="https://cdn.example.net/c.png?sig=1"
    )

    handle = await wp.upload(account(), UploadHandle(state={"tagIds": []}), article_request(thumbnail=source), Sink())

    assert handle.state["featuredMedia"] == 90
    fetched = server.made("GET")[0]
    assert fetched.host == "cdn.example.net"
    assert "authorization" not in fetched.headers


async def test_publishing_posts_html_with_the_embed_block_term_ids_and_featured_media() -> None:
    created = json_response(201, {"id": 301, "link": "https://blog.example.com/how-tides-work/", "status": "publish"})
    wp, server = provider(Routes().on("POST", "/wp-json/wp/v2/posts", created))
    handle = UploadHandle(state={"tagIds": [11, 12], "featuredMedia": 77}, completed=True)

    result = await wp.publish(account(), handle, article_request())

    call = server.made("POST", "/wp-json/wp/v2/posts")[0]
    body = call.json()
    assert call.headers["authorization"] == BASIC
    assert call.headers["content-type"] == "application/json"
    assert body["title"] == "How tides work"
    assert body["status"] == "publish"
    assert body["tags"] == [11, 12]
    assert body["featured_media"] == 77
    assert body["excerpt"] == "A short tour of the tides."
    assert body["content"].startswith("<!-- wp:embed ")
    assert f"\n{WATCH}\n" in body["content"]
    assert "<h2>Tides</h2><p>The moon pulls.</p>" in body["content"]
    assert 'Originally published at <a href="https://motionile.example/s/abc">' in body["content"]
    assert (result.external_post_id, result.external_url) == ("301", "https://blog.example.com/how-tides-work/")


async def test_a_draft_with_the_link_embed_style_has_no_embed_block_and_no_optional_fields() -> None:
    created = json_response(201, {"id": 302, "link": "https://blog.example.com/?p=302"})
    wp, server = provider(Routes().on("POST", "/wp-json/wp/v2/posts", created))
    request = article_request(
        settings={"status": "draft", "embed_style": "link"},
        article={"html": "<p>Body</p>"},
        canonical_url=None,
        hashtags=(),
    )

    await wp.publish(account(), UploadHandle(state={"tagIds": [], "featuredMedia": None}), request)

    body = server.made("POST", "/wp-json/wp/v2/posts")[0].json()
    assert body["status"] == "draft"
    assert set(body) == {"title", "content", "status"}
    assert body["content"] == f'<p><a href="{WATCH}">Watch the video</a></p>\n\n<p>Body</p>'


async def test_publishing_without_a_checkpoint_resolves_the_assets_first_and_creates_once() -> None:
    routes = asset_routes().on("POST", "/wp-json/wp/v2/posts", json_response(201, {"id": 5, "link": "https://x/p"}))
    wp, server = provider(routes)

    await wp.publish(account(), UploadHandle(), article_request())

    post = server.made("POST", "/wp-json/wp/v2/posts")[0].json()
    assert post["tags"] == [11, 12]
    assert post["featured_media"] == 77
    assert len(server.made("POST", "/wp-json/wp/v2/posts")) == 1


@pytest.mark.parametrize(
    ("response", "error_class", "ambiguous"),
    [
        (
            rest_error(401, "rest_cannot_create"),
            ErrorClass.AUTH,
            False,
        ),
        (
            rest_error(403, "rest_cannot_create"),
            ErrorClass.REJECTED,
            False,
        ),
        (
            rest_error(400, "rest_invalid_param"),
            ErrorClass.VALIDATION,
            False,
        ),
        (
            rest_error(404, "rest_no_route"),
            ErrorClass.REJECTED,
            False,
        ),
        (httpx.Response(429, text="slow", headers={"Retry-After": "12"}), ErrorClass.RATE_LIMITED, False),
        (httpx.Response(412, text="hash"), ErrorClass.TRANSIENT, True),
        (httpx.Response(502, text="<html>proxy</html>"), ErrorClass.TRANSIENT, True),
        (httpx.Response(500, text="PHP Fatal error"), ErrorClass.TRANSIENT, True),
    ],
)
async def test_create_failures_are_classified_and_the_post_is_never_created_twice(
    response: httpx.Response, error_class: ErrorClass, ambiguous: bool
) -> None:
    wp, server = provider(Routes().on("POST", "/wp-json/wp/v2/posts", response))

    with pytest.raises(ProviderCallError) as raised:
        await wp.publish(account(), UploadHandle(state={"tagIds": [], "featuredMedia": None}), article_request())

    classified = wp.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (error_class, ambiguous)
    assert len(server.made("POST", "/wp-json/wp/v2/posts")) == 1


async def test_a_created_post_without_an_id_and_a_timeout_are_ambiguous() -> None:
    wp, server = provider(
        Routes().on("POST", "/wp-json/wp/v2/posts", json_response(201, {"link": "x"}), httpx.ReadTimeout("slow"))
    )
    handle = UploadHandle(state={"tagIds": [], "featuredMedia": None})

    with pytest.raises(ProviderCallError) as unreadable:
        await wp.publish(account(), handle, article_request())
    with pytest.raises(httpx.ReadTimeout) as timed_out:
        await wp.publish(account(), handle, article_request())

    for error in (unreadable.value, timed_out.value):
        classified = wp.classify_error(error, Stage.PUBLISH)
        assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)
    assert len(server.made("POST")) == 2


async def test_remote_messages_never_carry_the_password_or_the_basic_header() -> None:
    echo = json_response(
        401,
        {"code": "incorrect_password", "message": f"Bad {APP_KEY} sent as {BASIC} for ada", "data": {"status": 401}},
    )
    wp, _ = provider(Routes().on("POST", "/wp-json/wp/v2/posts", echo))

    with pytest.raises(ProviderCallError) as raised:
        await wp.publish(account(), UploadHandle(state={"tagIds": [], "featuredMedia": None}), article_request())

    secret_forms = (APP_KEY, BASIC, BASIC.removeprefix("Basic "))
    classified = wp.classify_error(raised.value, Stage.PUBLISH)
    assert not any(form in raised.value.message or form in classified.message for form in secret_forms)


def window() -> StatusQuery:
    return StatusQuery(NOW - timedelta(minutes=1), NOW + timedelta(minutes=1), title="How tides work")


async def test_the_status_lookup_searches_all_statuses_and_matches_title_and_time() -> None:
    listing = [
        {
            "id": 1,
            "title": {"raw": "How tides work", "rendered": "How tides work"},
            "date_gmt": "2026-09-01T09:00:00",
            "modified_gmt": "2026-09-01T09:00:00",
            "link": "https://blog.example.com/old",
        },
        {
            "id": 2,
            "title": {"raw": "How tides work", "rendered": "How tides work"},
            "date_gmt": "2026-11-02T12:00:05",
            "modified_gmt": "2026-11-02T12:00:05",
            "link": "https://blog.example.com/?p=2",
        },
    ]
    wp, server = provider(Routes().on("GET", "/wp-json/wp/v2/posts", json_response(200, listing)))

    status = await wp.fetch_status(account(), window())

    query = server.calls[0].query
    assert query["status"] == "draft,publish,pending,future,private"
    assert query["search"] == "How tides work"
    assert query["context"] == "edit"
    assert (status.state, status.external_post_id, status.external_url) == (
        PostState.PUBLISHED,
        "2",
        "https://blog.example.com/?p=2",
    )


async def test_the_status_lookup_by_id_and_a_miss() -> None:
    direct = Routes().on(
        "GET", "/wp-json/wp/v2/posts/9", json_response(200, {"id": 9, "link": "https://blog.example.com/nine"})
    )
    wp, _ = provider(direct)
    found = await wp.fetch_status(account(), StatusQuery(NOW, NOW, external_post_id="9"))
    missing, _ = provider(Routes().on("GET", "/wp-json/wp/v2/posts", json_response(200, [])))
    none = await missing.fetch_status(account(), window())
    untitled = await missing.fetch_status(account(), StatusQuery(NOW, NOW))

    assert (found.state, found.external_url) == (PostState.PUBLISHED, "https://blog.example.com/nine")
    assert none.state is PostState.NOT_FOUND
    assert untitled.state is PostState.NOT_FOUND
