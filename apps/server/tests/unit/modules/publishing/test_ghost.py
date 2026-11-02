import base64
import hashlib
import hmac
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import jwt
import orjson
import pytest
from pydantic import SecretStr
from tests.fakes.blog_http import BlogServer, Call, Routes, json_response

from motionile.core.clock import FrozenClock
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
from motionile.modules.publishing.providers.ghost import (
    AdminKey,
    GhostProvider,
    accept_version,
    admin_token,
    admin_url,
    split_admin_key,
)

KEY_ID = "64f0c0ffee1234567890abcd"
KEY_HEX = "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff"
ADMIN_KEY = f"{KEY_ID}:{KEY_HEX}"
SITE = "https://magazine.example.com"
BASE = "/ghost/api/admin"
NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
TARGET = UUID("01939a5e-0000-7000-8000-0000000000e1")
ACCOUNT = UUID("01939a5e-0000-7000-8000-0000000000a1")
WATCH = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
PNG = b"\x89PNG\r\n\x1a\nfake-image-bytes"
SITE_INFO = {
    "site": {
        "title": "The Magazine",
        "url": "https://magazine.example.com",
        "version": "6.74.0",
        "icon": "https://magazine.example.com/content/images/icon.png",
    }
}


def base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def ghost_error(status: int, kind: str, key: str = "type") -> httpx.Response:
    return json_response(status, {"errors": [{"message": f"{kind} happened", key: kind}]})


def provider(responder: Routes | None = None, dns: dict[str, str] | None = None) -> tuple[GhostProvider, BlogServer]:
    server = BlogServer(responder or Routes(), allowed_hosts=None, dns=dns)
    return GhostProvider(ProviderConfig(platform=Platform.GHOST), server.client, FrozenClock(NOW)), server


def connect_request(site: str = SITE, key: str = ADMIN_KEY) -> ConnectRequest:
    return ConnectRequest(credentials={"site_url": SecretStr(site), "admin_api_key": SecretStr(key)})


def connected_routes() -> Routes:
    return (
        Routes()
        .on("GET", f"{BASE}/site/", json_response(200, SITE_INFO))
        .on("GET", f"{BASE}/posts/", json_response(200, {"posts": [{"id": "1"}], "meta": {}}))
    )


def account(version: str = "v6.0") -> AccountContext:
    return AccountContext(
        account_id=ACCOUNT,
        external_account_id=SITE,
        tokens=TokenSet(access_token=SecretStr(ADMIN_KEY), extra={"site_url": SITE, "api_version": version}),
    )


def verified_claims(token: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        bytes.fromhex(KEY_HEX),
        algorithms=["HS256"],
        audience="/admin/",
        options={"verify_exp": False, "verify_iat": False},
    )


class Frames:
    def __init__(self, data: bytes) -> None:
        self.data = data

    async def open(self, offset: int = 0) -> AsyncIterator[bytes]:
        yield self.data[offset:]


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
    thumbnail=MediaSource(content_type="image/png", size_bytes=len(PNG), stream=Frames(PNG)),
)


def article_request(**changes: Any) -> PublishRequest:
    return replace(BASE_REQUEST, **changes)


def test_the_admin_token_carries_the_documented_header_claims_and_a_short_life() -> None:
    token = admin_token(AdminKey(KEY_ID, KEY_HEX), NOW)

    header_part, claims_part, _ = token.split(".")
    header = orjson.loads(base64.urlsafe_b64decode(header_part + "=="))
    claims = orjson.loads(base64.urlsafe_b64decode(claims_part + "=="))
    assert header == {"alg": "HS256", "kid": KEY_ID, "typ": "JWT"}
    assert claims["aud"] == "/admin/"
    assert isinstance(claims["iat"], int)
    assert isinstance(claims["exp"], int)
    assert claims["iat"] <= int(NOW.timestamp())
    assert 0 < claims["exp"] - int(NOW.timestamp()) <= 300
    assert claims["exp"] - claims["iat"] <= 300


def test_the_signature_verifies_with_the_hex_decoded_secret_and_not_with_its_text() -> None:
    token = admin_token(AdminKey(KEY_ID, KEY_HEX), NOW)

    signing_input, signature = token.rsplit(".", 1)
    expected = hmac.new(bytes.fromhex(KEY_HEX), signing_input.encode(), hashlib.sha256).digest()
    from_text = hmac.new(KEY_HEX.encode(), signing_input.encode(), hashlib.sha256).digest()
    assert signature == base64url(expected)
    assert signature != base64url(from_text)
    decoded = jwt.decode(
        token,
        bytes.fromhex(KEY_HEX),
        algorithms=["HS256"],
        audience="/admin/",
        options={"verify_exp": False, "verify_iat": False},
    )
    assert decoded["aud"] == "/admin/"
    with pytest.raises(jwt.InvalidSignatureError):
        jwt.decode(token, KEY_HEX.encode(), algorithms=["HS256"], audience="/admin/", options={"verify_exp": False})


def test_the_token_expires_and_is_rejected_after_five_minutes() -> None:
    now = datetime.now(UTC)
    fresh = admin_token(AdminKey(KEY_ID, KEY_HEX), now)
    stale = admin_token(AdminKey(KEY_ID, KEY_HEX), now - timedelta(minutes=10))
    secret = bytes.fromhex(KEY_HEX)

    assert jwt.decode(fresh, secret, algorithms=["HS256"], audience="/admin/")["aud"] == "/admin/"
    with pytest.raises(jwt.ExpiredSignatureError):
        jwt.decode(stale, secret, algorithms=["HS256"], audience="/admin/")


@pytest.mark.parametrize(
    "value",
    ["", "abc", f"{KEY_ID}:", f":{KEY_HEX}", f"{KEY_ID}:zz{KEY_HEX[2:]}", f"{KEY_ID}:{KEY_HEX[:-1]}", "a:b:c"],
)
def test_a_malformed_admin_key_is_refused_with_instructions(value: str) -> None:
    with pytest.raises(ProviderRejectedError) as raised:
        split_admin_key(value)

    assert raised.value.code == "ghost_key_malformed"


def test_versions_and_urls_are_derived_from_the_server_report() -> None:
    assert accept_version("6.74.0") == "v6.0"
    assert accept_version("v5.2") == "v5.0"
    assert accept_version("beta") is None
    assert accept_version(None) is None
    assert admin_url(SITE + BASE, "posts", {"limit": "1", "order": "created_at desc"}) == (
        f"{SITE}{BASE}/posts/?limit=1&order=created_at%20desc"
    )


def test_the_provider_accepts_any_public_host_and_documents_the_key() -> None:
    descriptor = provider_registry.descriptor(Platform.GHOST)

    assert descriptor.allowed_hosts is None
    assert [item.name for item in descriptor.credential_fields] == ["site_url", "admin_api_key"]
    assert "custom integration" in (descriptor.credential_fields[1].help or "")
    assert descriptor.credential_fields[1].secret


async def test_connecting_checks_the_site_unauthenticated_then_proves_the_key_with_a_signed_read() -> None:
    ghost, server = provider(connected_routes())

    result = await ghost.connect(connect_request(f"{SITE}/"))

    site_call, proof = server.calls
    assert (site_call.method, site_call.host, site_call.path) == ("GET", "magazine.example.com", f"{BASE}/site/")
    assert "authorization" not in site_call.headers
    assert proof.path == f"{BASE}/posts/"
    assert proof.query == {"limit": "1", "fields": "id"}
    assert proof.headers["accept-version"] == "v6.0"
    scheme, token = proof.headers["authorization"].split(" ", 1)
    assert scheme == "Ghost"
    assert jwt.get_unverified_header(token)["kid"] == KEY_ID
    assert verified_claims(token)["aud"] == "/admin/"
    draft = result.accounts[0]
    assert draft.identity.external_id == SITE
    assert (draft.identity.handle, draft.identity.display_name) == ("magazine.example.com", "The Magazine")
    assert draft.identity.avatar_url == "https://magazine.example.com/content/images/icon.png"
    assert draft.identity.account_type == "blog"
    assert draft.tokens.extra == {"site_url": SITE, "api_version": "v6.0"}
    assert draft.tokens.access_token.get_secret_value() == ADMIN_KEY
    assert ADMIN_KEY not in repr(draft.tokens)


async def test_each_request_gets_a_fresh_token_signed_for_its_own_moment() -> None:
    routes = (
        Routes()
        .on("GET", f"{BASE}/site/", json_response(200, SITE_INFO))
        .on("GET", f"{BASE}/posts/", json_response(200, {"posts": []}))
    )
    clock = FrozenClock(NOW)
    server = BlogServer(routes)
    ghost = GhostProvider(ProviderConfig(platform=Platform.GHOST), server.client, clock)

    await ghost.validate(account())
    clock.advance(timedelta(minutes=3))
    await ghost.validate(account())

    tokens = [call.headers["authorization"].removeprefix("Ghost ") for call in server.made("GET", f"{BASE}/posts/")]
    issued = [verified_claims(token)["iat"] for token in tokens]
    assert tokens[0] != tokens[1]
    assert issued[1] - issued[0] == 180


async def test_a_site_that_is_not_ghost_is_explained_and_an_old_version_is_refused() -> None:
    routes = Routes().on(
        "GET",
        f"{BASE}/site/",
        httpx.Response(404, text="<html>nope</html>"),
        json_response(200, {"site": {"title": "Old", "version": "4.48.0"}}),
        json_response(200, {"site": {"title": "No version"}}),
    )
    ghost, server = provider(routes)

    with pytest.raises(ProviderRejectedError) as missing:
        await ghost.connect(connect_request())
    with pytest.raises(ProviderRejectedError) as old:
        await ghost.connect(connect_request())
    with pytest.raises(ProviderRejectedError) as unversioned:
        await ghost.connect(connect_request())

    assert missing.value.code == "ghost_not_found"
    assert old.value.code == "ghost_version_unsupported"
    assert unversioned.value.code == "ghost_not_found"
    assert all("authorization" not in call.headers for call in server.calls)


@pytest.mark.parametrize("status", [401, 403])
async def test_a_wrong_key_is_a_403_in_practice_and_is_reported_as_rejected_either_way(status: int) -> None:
    denied = ghost_error(status, "NoPermissionError")
    routes = Routes().on("GET", f"{BASE}/site/", json_response(200, SITE_INFO)).on("GET", f"{BASE}/posts/", denied)
    ghost, _ = provider(routes)

    with pytest.raises(ProviderRejectedError) as raised:
        await ghost.connect(connect_request())

    assert raised.value.code == "ghost_key_rejected"


async def test_a_site_only_proof_is_never_enough_a_malformed_key_stops_before_any_request() -> None:
    ghost, server = provider()

    with pytest.raises(ProviderRejectedError) as raised:
        await ghost.connect(connect_request(key="not-a-key"))

    assert raised.value.code == "ghost_key_malformed"
    assert server.calls == []


@pytest.mark.parametrize(
    ("site", "reason"),
    [
        ("http://magazine.example.com", "site_url_not_https"),
        ("https://10.0.0.5", "site_url_ip_literal"),
        ("https://169.254.169.254", "site_url_ip_literal"),
        ("https://magazine.internal", "site_url_internal_host"),
        ("https://magazine.example.com:2368", "site_url_port"),
    ],
)
async def test_unsafe_site_addresses_are_refused_without_any_request(site: str, reason: str) -> None:
    ghost, server = provider()

    with pytest.raises(ProviderRejectedError) as raised:
        await ghost.connect(connect_request(site))

    assert raised.value.code == reason
    assert server.calls == []


@pytest.mark.parametrize(
    ("location", "message"),
    [
        ("http://169.254.169.254/ghost/api/admin/site/", "only https is allowed"),
        ("https://metadata.example/ghost/api/admin/site/", "forbidden address"),
    ],
)
async def test_redirects_to_private_or_metadata_addresses_are_blocked_and_no_key_is_sent(
    location: str, message: str
) -> None:
    redirect = httpx.Response(302, headers={"Location": location})
    ghost, server = provider(Routes().on("GET", f"{BASE}/site/", redirect), dns={"metadata.example": "169.254.169.254"})

    with pytest.raises(OutboundRequestBlockedError, match=message):
        await ghost.connect(connect_request())

    assert [call.host for call in server.calls] == ["magazine.example.com"]
    assert all("authorization" not in call.headers for call in server.calls)


async def test_a_redirect_to_another_public_host_is_reported_and_the_token_does_not_follow_it() -> None:
    def respond(call: Call) -> httpx.Response:
        if call.host == "magazine.example.com":
            return httpx.Response(301, headers={"Location": "https://ghost.example.org/ghost/api/admin/posts/"})
        return json_response(201, {"posts": [{"id": "1", "url": "https://ghost.example.org/p"}]})

    server = BlogServer(respond)
    ghost = GhostProvider(ProviderConfig(platform=Platform.GHOST), server.client, FrozenClock(NOW))
    handle = UploadHandle(state={"featureImage": None})

    with pytest.raises(ProviderRejectedError) as raised:
        await ghost.publish(account(), handle, article_request())

    assert raised.value.code == "site_url_redirected"
    elsewhere = [call for call in server.calls if call.host == "ghost.example.org"]
    assert elsewhere
    assert all("authorization" not in call.headers for call in elsewhere)


async def test_validation_proves_the_key_again_and_a_revoked_key_is_an_authentication_failure() -> None:
    routes = (
        Routes()
        .on("GET", f"{BASE}/site/", json_response(200, SITE_INFO))
        .on("GET", f"{BASE}/posts/", json_response(200, {"posts": []}), ghost_error(403, "NoPermissionError"))
    )
    ghost, _ = provider(routes)

    result = await ghost.validate(account())
    with pytest.raises(ProviderCallError) as raised:
        await ghost.validate(account())

    assert result.identity.display_name == "The Magazine"
    assert ghost.classify_error(raised.value, Stage.VALIDATE).error_class is ErrorClass.AUTH
    assert await ghost.refresh(account()) is not None


async def test_a_stored_connection_with_a_bad_site_or_key_is_refused_before_any_request() -> None:
    ghost, server = provider()
    bad_site = AccountContext(
        account_id=ACCOUNT,
        external_account_id="x",
        tokens=TokenSet(access_token=SecretStr(ADMIN_KEY), extra={"site_url": "http://127.0.0.1"}),
    )
    bad_key = AccountContext(
        account_id=ACCOUNT,
        external_account_id="x",
        tokens=TokenSet(access_token=SecretStr("nope"), extra={"site_url": SITE}),
    )

    with pytest.raises(ProviderRejectedError):
        await ghost.validate(bad_site)
    with pytest.raises(ProviderRejectedError):
        await ghost.validate(bad_key)

    assert server.calls == []


async def test_the_cover_is_uploaded_as_multipart_and_checkpointed() -> None:
    uploaded = json_response(201, {"images": [{"url": f"{SITE}/content/images/2026/11/cover.png", "ref": None}]})
    ghost, server = provider(Routes().on("POST", f"{BASE}/images/upload/", uploaded))
    sink = Sink()

    handle = await ghost.upload(account(), UploadHandle(), article_request(), sink)

    call = server.calls[0]
    boundary = call.headers["content-type"].split("boundary=")[1]
    assert call.headers["content-type"].startswith("multipart/form-data; boundary=")
    assert PNG in call.body
    assert b'name="file"; filename="cover.png"' in call.body
    assert b"Content-Type: image/png" in call.body
    assert b'name="purpose"\r\n\r\nimage' in call.body
    assert call.body.endswith(f"--{boundary}--\r\n".encode())
    assert call.headers["accept-version"] == "v6.0"
    assert handle.state == {"featureImage": f"{SITE}/content/images/2026/11/cover.png"}
    assert handle.completed
    assert sink.saved == [handle]


async def test_a_resumed_upload_does_not_upload_the_cover_again() -> None:
    ghost, server = provider()
    sink = Sink()

    handle = await ghost.upload(
        account(), UploadHandle(state={"featureImage": "https://x/y.png"}), article_request(), sink
    )

    assert handle.state == {"featureImage": "https://x/y.png"}
    assert server.calls == []


async def test_a_cover_the_site_cannot_take_is_skipped_but_an_authentication_failure_is_not() -> None:
    routes = Routes().on(
        "POST", f"{BASE}/images/upload/", ghost_error(422, "ValidationError"), ghost_error(403, "NoPermissionError")
    )
    ghost, _ = provider(routes)

    skipped = await ghost.upload(account(), UploadHandle(), article_request(), Sink())
    with pytest.raises(ProviderCallError) as raised:
        await ghost.upload(account(), UploadHandle(), article_request(), Sink())

    assert skipped.state == {"featureImage": None}
    assert ghost.classify_error(raised.value, Stage.UPLOAD).error_class is ErrorClass.AUTH


async def test_an_upload_answer_without_an_https_address_leaves_the_post_without_a_cover() -> None:
    ghost, _ = provider(
        Routes().on("POST", f"{BASE}/images/upload/", json_response(201, {"images": [{"url": "/content/x.png"}]}))
    )

    handle = await ghost.upload(account(), UploadHandle(), article_request(), Sink())

    assert handle.state == {"featureImage": None}


async def test_publishing_posts_html_source_with_the_card_wrapped_embed_and_every_field() -> None:
    created = json_response(
        201, {"posts": [{"id": "6543", "url": "https://magazine.example.com/how-tides-work/", "status": "published"}]}
    )
    ghost, server = provider(Routes().on("POST", f"{BASE}/posts/", created))
    handle = UploadHandle(state={"featureImage": f"{SITE}/content/images/cover.png"}, completed=True)

    result = await ghost.publish(account(), handle, article_request())

    call = server.calls[0]
    post = call.json()["posts"][0]
    assert call.query == {"source": "html"}
    assert call.headers["content-type"] == "application/json"
    assert verified_claims(call.headers["authorization"].removeprefix("Ghost "))["aud"] == "/admin/"
    assert post["title"] == "How tides work"
    assert post["status"] == "published"
    assert post["tags"] == ["Tides", "Moon"]
    assert post["feature_image"] == f"{SITE}/content/images/cover.png"
    assert post["canonical_url"] == "https://motionile.example/s/abc"
    assert post["custom_excerpt"] == "A short tour of the tides."
    assert post["html"].startswith("<!--kg-card-begin: html--><iframe ")
    assert 'src="https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"' in post["html"]
    assert "<!--kg-card-end: html-->" in post["html"]
    assert post["html"].endswith("<h2>Tides</h2><p>The moon pulls.</p>")
    assert (result.external_post_id, result.external_url) == ("6543", "https://magazine.example.com/how-tides-work/")


async def test_a_draft_with_the_link_embed_style_leaves_optional_fields_out() -> None:
    created = json_response(201, {"posts": [{"id": "1", "url": "https://magazine.example.com/p/draft/"}]})
    ghost, server = provider(Routes().on("POST", f"{BASE}/posts/", created))
    request = article_request(
        settings={"status": "draft", "embed_style": "link"},
        article={"html": "<p>Body</p>"},
        canonical_url=None,
        hashtags=(),
        thumbnail=None,
    )

    await ghost.publish(account(), UploadHandle(state={"featureImage": None}), request)

    post = server.calls[0].json()["posts"][0]
    assert post["status"] == "draft"
    assert set(post) == {"title", "html", "status"}
    assert post["html"] == f'<p><a href="{WATCH}">Watch the video</a></p>\n\n<p>Body</p>'


async def test_a_public_cover_address_is_used_when_no_upload_happened() -> None:
    created = json_response(201, {"posts": [{"id": "1", "url": "https://magazine.example.com/p/"}]})
    ghost, server = provider(Routes().on("POST", f"{BASE}/posts/", created))
    request = article_request(article={"html": "<p>x</p>", "coverImageUrl": "https://cdn.example.com/c.png"})

    await ghost.publish(account(), UploadHandle(state={"featureImage": None}), request)

    assert server.calls[0].json()["posts"][0]["feature_image"] == "https://cdn.example.com/c.png"


async def test_long_excerpts_and_many_tags_are_cut_to_ghost_friendly_sizes() -> None:
    created = json_response(201, {"posts": [{"id": "1", "url": "https://magazine.example.com/p/"}]})
    ghost, server = provider(Routes().on("POST", f"{BASE}/posts/", created))
    request = article_request(
        article={"html": "<p>x</p>", "summary": "word " * 200},
        hashtags=tuple(f"tag{number}" for number in range(30)),
    )

    await ghost.publish(account(), UploadHandle(state={"featureImage": None}), request)

    post = server.calls[0].json()["posts"][0]
    assert len(post["custom_excerpt"]) <= 300
    assert len(post["tags"]) == 10


@pytest.mark.parametrize(
    ("response", "error_class", "ambiguous"),
    [
        (ghost_error(403, "NoPermissionError"), ErrorClass.AUTH, False),
        (ghost_error(401, "UnauthorizedError"), ErrorClass.AUTH, False),
        (ghost_error(403, "NoPermissionError", key="errorType"), ErrorClass.AUTH, False),
        (ghost_error(422, "ValidationError"), ErrorClass.VALIDATION, False),
        (ghost_error(400, "BadRequestError"), ErrorClass.VALIDATION, False),
        (ghost_error(404, "NotFoundError"), ErrorClass.REJECTED, False),
        (ghost_error(429, "TooManyRequestsError"), ErrorClass.RATE_LIMITED, False),
        (ghost_error(500, "InternalServerError"), ErrorClass.TRANSIENT, True),
        (httpx.Response(502, text="<html>bad gateway</html>"), ErrorClass.TRANSIENT, True),
    ],
)
async def test_create_failures_are_classified_and_the_post_is_never_created_twice(
    response: httpx.Response, error_class: ErrorClass, ambiguous: bool
) -> None:
    ghost, server = provider(Routes().on("POST", f"{BASE}/posts/", response))

    with pytest.raises(ProviderCallError) as raised:
        await ghost.publish(account(), UploadHandle(state={"featureImage": None}), article_request())

    classified = ghost.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (error_class, ambiguous)
    assert len(server.made("POST", f"{BASE}/posts/")) == 1


async def test_a_created_post_without_an_id_and_a_timeout_are_ambiguous() -> None:
    routes = Routes().on("POST", f"{BASE}/posts/", json_response(201, {"posts": []}), httpx.ReadTimeout("slow"))
    ghost, server = provider(routes)
    handle = UploadHandle(state={"featureImage": None})

    with pytest.raises(ProviderCallError) as unreadable:
        await ghost.publish(account(), handle, article_request())
    with pytest.raises(httpx.ReadTimeout) as timed_out:
        await ghost.publish(account(), handle, article_request())

    for error in (unreadable.value, timed_out.value):
        classified = ghost.classify_error(error, Stage.PUBLISH)
        assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)
    assert len(server.made("POST")) == 2


async def test_remote_messages_never_carry_the_key_or_the_token() -> None:
    echo = json_response(
        403,
        {"errors": [{"message": f"Key {ADMIN_KEY} or secret {KEY_HEX} failed", "type": "NoPermissionError"}]},
    )
    ghost, _ = provider(Routes().on("POST", f"{BASE}/posts/", echo))

    with pytest.raises(ProviderCallError) as raised:
        await ghost.publish(account(), UploadHandle(state={"featureImage": None}), article_request())

    classified = ghost.classify_error(raised.value, Stage.PUBLISH)
    for secret in (ADMIN_KEY, KEY_HEX):
        assert secret not in raised.value.message
        assert secret not in classified.message


def window() -> StatusQuery:
    return StatusQuery(NOW - timedelta(minutes=1), NOW + timedelta(minutes=1), title="How tides work")


async def test_the_status_lookup_lists_recent_posts_and_matches_title_and_time() -> None:
    listing = {
        "posts": [
            {
                "id": "old",
                "title": "How tides work",
                "url": "https://magazine.example.com/old/",
                "created_at": "2026-09-01T09:00:00.000Z",
                "updated_at": "2026-09-01T09:00:00.000Z",
            },
            {
                "id": "new",
                "title": "How tides work",
                "url": "https://magazine.example.com/new/",
                "created_at": "2026-11-02T12:00:04.000Z",
                "updated_at": "2026-11-02T12:00:04.000Z",
            },
        ]
    }
    ghost, server = provider(Routes().on("GET", f"{BASE}/posts/", json_response(200, listing)))

    status = await ghost.fetch_status(account(), window())

    query = server.calls[0].query
    assert query["order"] == "created_at desc"
    assert query["limit"] == "20"
    assert (status.state, status.external_post_id, status.external_url) == (
        PostState.PUBLISHED,
        "new",
        "https://magazine.example.com/new/",
    )


async def test_the_status_lookup_finds_by_id_and_reports_a_miss() -> None:
    listing = {"posts": [{"id": "abc", "title": "Other", "url": "https://magazine.example.com/abc/"}]}
    ghost, _ = provider(Routes().on("GET", f"{BASE}/posts/", json_response(200, listing)))

    by_id = await ghost.fetch_status(account(), StatusQuery(NOW, NOW, external_post_id="abc"))
    miss = await ghost.fetch_status(account(), window())

    assert (by_id.state, by_id.external_post_id) == (PostState.PUBLISHED, "abc")
    assert miss.state is PostState.NOT_FOUND
