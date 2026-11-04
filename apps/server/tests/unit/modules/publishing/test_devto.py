from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.blog_http import BlogServer, Call, Routes, json_response

from motionile.core.clock import FrozenClock
from motionile.modules.publishing import Platform
from motionile.modules.publishing.providers import (
    AccountContext,
    ConnectRequest,
    ErrorClass,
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
from motionile.modules.publishing.providers.devto import DevtoProvider, devto_tags

KEY = "devto-key-0123456789abcdef"
NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
TARGET = UUID("01939a5e-0000-7000-8000-0000000000e1")
ACCOUNT = UUID("01939a5e-0000-7000-8000-0000000000a1")
WATCH = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
PROFILE = {
    "type_of": "user",
    "id": 42,
    "username": "ada",
    "name": "Ada",
    "profile_image": "https://img.example/ada.png",
}


def provider(responder: Routes | None = None) -> tuple[DevtoProvider, BlogServer]:
    server = BlogServer(responder or Routes(), allowed_hosts=DevtoProvider.descriptor.allowed_hosts)
    return DevtoProvider(ProviderConfig(platform=Platform.DEVTO), server.client, FrozenClock(NOW)), server


def context() -> AccountContext:
    return AccountContext(account_id=ACCOUNT, external_account_id="42", tokens=TokenSet(access_token=SecretStr(KEY)))


BASE_REQUEST = PublishRequest(
    target_id=TARGET,
    title="How tides work",
    hashtags=("#Python", "AI Tools", "web-dev", "Data!", "fifth"),
    article={
        "markdown": "## Tides\n\nThe moon pulls.",
        "summary": "A short tour of the tides.",
        "coverImageUrl": "https://cdn.example.com/cover.png",
    },
    embed_url=WATCH,
    canonical_url="https://motionile.example/s/abc",
    settings={"status": "published"},
)


def article_request(**changes: Any) -> PublishRequest:
    return replace(BASE_REQUEST, **changes)


def created(post_id: int = 7, url: str | None = "https://dev.to/ada/how-tides-work-1abc") -> httpx.Response:
    body: dict[str, object] = {"id": post_id, "title": "How tides work"}
    if url is not None:
        body["url"] = url
    return json_response(201, body)


def posted(server: BlogServer) -> Call:
    calls = server.made("POST", "/api/articles")
    assert len(calls) == 1
    return calls[0]


def test_the_provider_is_registered_for_a_fixed_host_and_explains_where_to_find_the_key() -> None:
    descriptor = provider_registry.descriptor(Platform.DEVTO)

    assert descriptor.allowed_hosts == ("dev.to",)
    assert [item.name for item in descriptor.credential_fields] == ["api_key"]
    assert descriptor.credential_fields[0].help_url == "https://dev.to/settings/extensions"
    assert "Generate API Key" in (descriptor.credential_fields[0].help or "")


async def test_connecting_reads_the_identity_with_the_versioned_headers_and_keeps_the_key_secret() -> None:
    dev, server = provider(Routes().on("GET", "/api/users/me", json_response(200, PROFILE)))

    result = await dev.connect(ConnectRequest(credentials={"api_key": SecretStr(f"  {KEY} ")}))

    call = server.calls[0]
    assert (call.method, call.host, call.path) == ("GET", "dev.to", "/api/users/me")
    assert call.headers["api-key"] == KEY
    assert call.headers["accept"] == "application/vnd.forem.api-v1+json"
    draft = result.accounts[0]
    assert draft.identity.external_id == "42"
    assert (draft.identity.handle, draft.identity.display_name) == ("ada", "Ada")
    assert draft.identity.avatar_url == "https://img.example/ada.png"
    assert draft.tokens.access_token.get_secret_value() == KEY
    assert KEY not in repr(draft.tokens)


async def test_a_rejected_or_missing_key_is_a_clear_connect_rejection() -> None:
    dev, _ = provider(Routes().on("GET", "/api/users/me", json_response(401, {"error": "unauthorized", "status": 401})))

    with pytest.raises(ProviderRejectedError) as rejected:
        await dev.connect(ConnectRequest(credentials={"api_key": SecretStr(KEY)}))
    with pytest.raises(ProviderRejectedError) as missing:
        await dev.connect(ConnectRequest())

    assert rejected.value.code == "devto_key_rejected"
    assert missing.value.code == "devto_key_missing"


async def test_an_identity_without_an_id_falls_back_to_the_username_and_without_both_is_refused() -> None:
    routes = Routes().on("GET", "/api/users/me", json_response(200, {"username": "ada"}), json_response(200, {}))
    dev, _ = provider(routes)

    first = await dev.connect(ConnectRequest(credentials={"api_key": SecretStr(KEY)}))
    with pytest.raises(ProviderRejectedError) as unreadable:
        await dev.connect(ConnectRequest(credentials={"api_key": SecretStr(KEY)}))

    assert first.accounts[0].identity.external_id == "ada"
    assert unreadable.value.code == "devto_identity_unreadable"


async def test_api_keys_do_not_expire_so_a_refresh_returns_the_same_tokens() -> None:
    dev, server = provider()
    account = context()

    assert await dev.refresh(account) is account.tokens
    assert server.calls == []


async def test_validation_reports_a_revoked_key_as_an_authentication_failure() -> None:
    dev, _ = provider(Routes().on("GET", "/api/users/me", json_response(401, {"error": "unauthorized"})))

    with pytest.raises(ProviderCallError) as raised:
        await dev.validate(context())

    assert dev.classify_error(raised.value, Stage.VALIDATE).error_class is ErrorClass.AUTH


async def test_publishing_sends_one_article_with_every_documented_field() -> None:
    dev, server = provider(Routes().on("POST", "/api/articles", created()))

    result = await dev.publish(context(), UploadHandle(), article_request())

    call = posted(server)
    article = call.json()["article"]
    assert call.headers["api-key"] == KEY
    assert call.headers["content-type"] == "application/json"
    assert call.headers["accept"] == "application/vnd.forem.api-v1+json"
    assert article["title"] == "How tides work"
    assert article["published"] is True
    assert article["tags"] == "python,aitools,webdev,data"
    assert article["main_image"] == "https://cdn.example.com/cover.png"
    assert article["canonical_url"] == "https://motionile.example/s/abc"
    assert article["description"] == "A short tour of the tides."
    assert article["body_markdown"] == f"{{% embed {WATCH} %}}\n\n## Tides\n\nThe moon pulls."
    assert (result.external_post_id, result.external_url) == ("7", "https://dev.to/ada/how-tides-work-1abc")


async def test_an_article_is_a_draft_unless_published_is_asked_for() -> None:
    dev, server = provider(Routes().on("POST", "/api/articles", created()))

    await dev.publish(context(), UploadHandle(), article_request(settings={}))

    article = posted(server).json()["article"]
    assert article["published"] is False


async def test_optional_fields_are_left_out_and_other_addresses_become_links() -> None:
    dev, server = provider(Routes().on("POST", "/api/articles", created()))
    request = article_request(
        hashtags=(),
        article={"markdown": "Body"},
        embed_url="https://motionile.example/s/xyz?a=(1)",
        canonical_url=None,
    )

    await dev.publish(context(), UploadHandle(), request)

    article = posted(server).json()["article"]
    assert set(article) == {"title", "body_markdown", "published"}
    assert article["body_markdown"].startswith("[Watch the video](https://motionile.example/s/xyz?a=%281%29)")


async def test_the_link_embed_style_skips_the_liquid_tag_even_for_youtube() -> None:
    dev, server = provider(Routes().on("POST", "/api/articles", created()))

    await dev.publish(context(), UploadHandle(), article_request(settings={"embed_style": "link"}))

    assert posted(server).json()["article"]["body_markdown"].startswith(f"[Watch the video]({WATCH})")


async def test_liquid_syntax_in_generated_text_is_wrapped_so_it_cannot_run() -> None:
    dev, server = provider(Routes().on("POST", "/api/articles", created()))
    request = article_request(article={"markdown": "Use {% user ada %} and {{ x }}"}, embed_url=None)

    await dev.publish(context(), UploadHandle(), request)

    body = posted(server).json()["article"]["body_markdown"]
    assert body == "{% raw %}\nUse {% user ada %} and {{ x }}\n{% endraw %}"


async def test_an_article_that_closes_the_raw_block_itself_is_refused_before_any_request() -> None:
    dev, server = provider()
    request = article_request(article={"markdown": "{% endraw %}{% embed http://169.254.169.254 %}"}, embed_url=None)

    with pytest.raises(ProviderCallError) as raised:
        await dev.publish(context(), UploadHandle(), request)

    assert dev.classify_error(raised.value, Stage.PUBLISH).error_class is ErrorClass.VALIDATION
    assert server.calls == []


@pytest.mark.parametrize(
    "request_values",
    [
        {"title": None, "article": {"markdown": "x"}},
        {"article": {}},
        {"settings": {"status": "scheduled"}},
        {"settings": {"embed_style": "iframe"}},
        {"canonical_url": "http://example.com/a"},
        {"embed_url": "javascript:alert(1)"},
    ],
)
async def test_invalid_article_inputs_are_validation_errors_that_never_reach_the_network(
    request_values: dict[str, object],
) -> None:
    dev, server = provider()

    with pytest.raises(ProviderCallError) as raised:
        await dev.publish(context(), UploadHandle(), article_request(**request_values))

    classified = dev.classify_error(raised.value, Stage.PUBLISH)
    assert classified.error_class is ErrorClass.VALIDATION
    assert not classified.ambiguous
    assert server.calls == []


def test_tags_are_reduced_to_four_lowercase_alphanumeric_words() -> None:
    assert devto_tags(("#Python", "python", "AI Tools", "c++", "---", "a", "b", "c")) == [
        "python",
        "aitools",
        "c",
        "a",
    ]


async def test_a_created_article_without_an_address_is_found_in_the_own_article_list() -> None:
    listing = [
        {"id": 5, "title": "Older", "url": "https://dev.to/ada/older", "created_at": "2026-10-01T10:00:00Z"},
        {"id": 8, "title": "How tides work", "url": "https://dev.to/ada/found", "created_at": "2026-11-02T12:00:30Z"},
    ]
    routes = (
        Routes()
        .on("POST", "/api/articles", created(post_id=8, url=None))
        .on("GET", "/api/articles/me/all", json_response(200, listing))
    )
    dev, server = provider(routes)

    result = await dev.publish(context(), UploadHandle(), article_request())

    assert (result.external_post_id, result.external_url) == ("8", "https://dev.to/ada/found")
    assert server.made("GET", "/api/articles/me/all")[0].query == {"per_page": "100"}


async def test_a_created_article_that_cannot_be_identified_keeps_the_id_or_becomes_ambiguous() -> None:
    routes = (
        Routes()
        .on("POST", "/api/articles", created(post_id=9, url=None), json_response(201, {"ok": True}))
        .on("GET", "/api/articles/me/all", json_response(200, []))
    )
    dev, _ = provider(routes)

    with_id = await dev.publish(context(), UploadHandle(), article_request())
    with pytest.raises(ProviderCallError) as raised:
        await dev.publish(context(), UploadHandle(), article_request())

    classified = dev.classify_error(raised.value, Stage.PUBLISH)
    assert (with_id.external_post_id, with_id.external_url) == ("9", None)
    assert classified.error_class is ErrorClass.TRANSIENT
    assert classified.ambiguous


@pytest.mark.parametrize(
    ("response", "error_class", "ambiguous"),
    [
        (json_response(401, {"error": "unauthorized"}), ErrorClass.AUTH, False),
        (json_response(422, {"error": "Title can't be blank", "status": 422}), ErrorClass.VALIDATION, False),
        (json_response(403, {"error": "forbidden"}), ErrorClass.REJECTED, False),
        (json_response(404, {"error": "not found"}), ErrorClass.REJECTED, False),
        (json_response(429, {"error": "Rate limit reached"}, {"Retry-After": "30"}), ErrorClass.RATE_LIMITED, False),
        (httpx.Response(500, text="boom"), ErrorClass.TRANSIENT, True),
        (httpx.Response(503, text="<html>maintenance</html>"), ErrorClass.TRANSIENT, True),
    ],
)
async def test_create_failures_are_classified_and_never_retried(
    response: httpx.Response, error_class: ErrorClass, ambiguous: bool
) -> None:
    dev, server = provider(Routes().on("POST", "/api/articles", response))

    with pytest.raises(ProviderCallError) as raised:
        await dev.publish(context(), UploadHandle(), article_request())

    classified = dev.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (error_class, ambiguous)
    assert len(server.made("POST")) == 1


async def test_a_rate_limit_carries_the_retry_after_header_and_a_default_otherwise() -> None:
    routes = Routes().on(
        "POST",
        "/api/articles",
        json_response(429, {"error": "slow"}, {"Retry-After": "45"}),
        json_response(429, {"error": "slow"}),
    )
    dev, _ = provider(routes)

    with pytest.raises(ProviderCallError) as explicit:
        await dev.publish(context(), UploadHandle(), article_request())
    with pytest.raises(ProviderCallError) as implicit:
        await dev.publish(context(), UploadHandle(), article_request())

    assert dev.classify_error(explicit.value, Stage.PUBLISH).retry_after == timedelta(seconds=45)
    assert dev.classify_error(implicit.value, Stage.PUBLISH).retry_after == timedelta(minutes=15)


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("slow"), httpx.ConnectError("reset")])
async def test_a_timeout_or_reset_after_create_is_ambiguous_and_the_create_is_not_repeated(
    failure: Exception,
) -> None:
    dev, server = provider(Routes().on("POST", "/api/articles", failure))

    with pytest.raises(httpx.HTTPError) as raised:
        await dev.publish(context(), UploadHandle(), article_request())

    classified = dev.classify_error(raised.value, Stage.PUBLISH)
    assert classified.error_class is ErrorClass.TRANSIENT
    assert classified.ambiguous
    assert len(server.made("POST")) == 1


async def test_remote_messages_never_carry_the_key_into_a_classified_error() -> None:
    echo = json_response(422, {"error": f"Invalid api-key {KEY} for request"})
    dev, _ = provider(Routes().on("POST", "/api/articles", echo))

    with pytest.raises(ProviderCallError) as raised:
        await dev.publish(context(), UploadHandle(), article_request())

    classified = dev.classify_error(raised.value, Stage.PUBLISH)
    assert KEY not in raised.value.message
    assert KEY not in classified.message
    assert KEY not in repr(raised.value)


def window() -> StatusQuery:
    return StatusQuery(NOW - timedelta(minutes=1), NOW + timedelta(minutes=1), title="How tides work")


LISTING = [
    {"id": 1, "title": "How tides work", "url": "https://dev.to/ada/old", "created_at": "2026-09-01T09:00:00Z"},
    {"id": 2, "title": "Other", "url": "https://dev.to/ada/other", "created_at": "2026-11-02T12:00:10Z"},
    {"id": 3, "title": "How tides work", "url": "https://dev.to/ada/new", "published_at": "2026-11-02T12:00:20Z"},
]


async def test_the_status_lookup_matches_title_and_time_and_ignores_older_namesakes() -> None:
    dev, server = provider(Routes().on("GET", "/api/articles/me/all", json_response(200, LISTING)))

    status = await dev.fetch_status(context(), window())

    assert (status.state, status.external_post_id, status.external_url) == (
        PostState.PUBLISHED,
        "3",
        "https://dev.to/ada/new",
    )
    assert server.calls[0].headers["api-key"] == KEY


async def test_the_status_lookup_finds_by_id_and_reports_not_found_when_nothing_matches() -> None:
    dev, _ = provider(Routes().on("GET", "/api/articles/me/all", json_response(200, LISTING)))

    by_id = await dev.fetch_status(context(), StatusQuery(NOW, NOW, external_post_id="2"))
    nothing = await dev.fetch_status(context(), StatusQuery(NOW, NOW, title="Unknown"))
    outside = await dev.fetch_status(
        context(), StatusQuery(NOW + timedelta(days=1), NOW + timedelta(days=2), title="How tides work")
    )

    assert (by_id.state, by_id.external_post_id) == (PostState.PUBLISHED, "2")
    assert nothing.state is PostState.NOT_FOUND
    assert outside.state is PostState.NOT_FOUND


async def test_an_unreadable_status_listing_is_a_failure_not_a_missing_article() -> None:
    dev, _ = provider(Routes().on("GET", "/api/articles/me/all", httpx.Response(502, text="bad gateway")))

    with pytest.raises(ProviderCallError):
        await dev.fetch_status(context(), window())
