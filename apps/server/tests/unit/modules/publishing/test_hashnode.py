from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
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
from motionile.modules.publishing.providers.hashnode import HashnodeProvider, hashnode_tags

CREDENTIAL = "hashnode-token-0123456789abcdef"
NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
TARGET = UUID("01939a5e-0000-7000-8000-0000000000e1")
ACCOUNT = UUID("01939a5e-0000-7000-8000-0000000000a1")
PUBLICATION = "5f1e2d3c4b5a69788796a5b4"
OTHER_PUBLICATION = "6a1e2d3c4b5a69788796a5b9"
WATCH = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
PRO_MESSAGE = "This publication needs a Pro plan to use the API"


def graphql(data: object = None, errors: list[dict[str, object]] | None = None) -> httpx.Response:
    body: dict[str, object] = {"data": data}
    if errors is not None:
        body["errors"] = errors
    return json_response(200, body)


def failure(code: str, message: str = "Something went wrong") -> httpx.Response:
    return graphql(None, [{"message": message, "extensions": {"code": code}}])


def profile(*publications: tuple[str, str]) -> httpx.Response:
    edges = [
        {"node": {"id": item, "title": title, "url": f"https://{title.lower()}.hashnode.dev"}}
        for item, title in publications
    ]
    return graphql(
        {
            "me": {
                "id": "u1",
                "username": "ada",
                "name": "Ada",
                "profilePicture": "https://cdn.example/ada.png",
                "publications": {"edges": edges},
            }
        }
    )


def publication(publication_id: str = PUBLICATION, title: str = "Ada") -> httpx.Response:
    return graphql(
        {"publication": {"id": publication_id, "title": title, "url": f"https://{title.lower()}.hashnode.dev"}}
    )


def provider(responder: Routes | None = None, at: datetime = NOW) -> tuple[HashnodeProvider, BlogServer]:
    server = BlogServer(responder or Routes(), allowed_hosts=HashnodeProvider.descriptor.allowed_hosts)
    return HashnodeProvider(ProviderConfig(platform=Platform.HASHNODE), server.client, FrozenClock(at)), server


def account() -> AccountContext:
    return AccountContext(
        account_id=ACCOUNT,
        external_account_id=PUBLICATION,
        tokens=TokenSet(access_token=SecretStr(CREDENTIAL), extra={"publication_id": PUBLICATION}),
    )


BASE_REQUEST = PublishRequest(
    target_id=TARGET,
    title="How tides work",
    hashtags=("Python", "AI Tools", "python"),
    article={"markdown": "## Tides\n\nThe moon pulls.", "coverImageUrl": "https://cdn.example.com/cover.png"},
    embed_url=WATCH,
    canonical_url="https://motionile.example/s/abc",
    settings={"status": "published"},
)


def article_request(**changes: Any) -> PublishRequest:
    return replace(BASE_REQUEST, **changes)


def sent_input(server: BlogServer) -> dict[str, Any]:
    calls = server.made("POST")
    assert len(calls) == 1
    return calls[0].json()["variables"]["input"]


def graphql_query(call: Call) -> str:
    return call.json()["query"]


def test_the_provider_is_registered_for_the_current_endpoint_only() -> None:
    descriptor = provider_registry.descriptor(Platform.HASHNODE)

    assert descriptor.allowed_hosts == ("gql-beta.hashnode.com",)
    assert [item.name for item in descriptor.credential_fields] == ["api_key", "publication_id"]
    assert descriptor.credential_fields[1].required is False
    assert "Developer" in (descriptor.credential_fields[0].help or "")


async def test_connecting_with_one_publication_checks_the_token_and_the_pro_gate() -> None:
    routes = Routes().on("POST", "/", profile((PUBLICATION, "Ada")), publication())
    hashnode, server = provider(routes)

    result = await hashnode.connect(ConnectRequest(credentials={"api_key": SecretStr(f" {CREDENTIAL} ")}))

    first, second = server.calls
    assert (first.method, first.host, first.path) == ("POST", "gql-beta.hashnode.com", "/")
    assert first.headers["authorization"] == f"Bearer {CREDENTIAL}"
    assert first.headers["content-type"] == "application/json"
    assert "me {" in graphql_query(first)
    assert "publication(id: $id)" in graphql_query(second)
    assert second.json()["variables"] == {"id": PUBLICATION}
    draft = result.accounts[0]
    assert draft.identity.external_id == PUBLICATION
    assert (draft.identity.handle, draft.identity.display_name) == ("ada.hashnode.dev", "Ada")
    assert draft.identity.avatar_url == "https://cdn.example/ada.png"
    assert draft.tokens.extra == {"publication_id": PUBLICATION}
    assert CREDENTIAL not in repr(draft.tokens)


async def test_several_publications_need_a_choice_that_lists_their_ids() -> None:
    routes = Routes().on("POST", "/", profile((PUBLICATION, "Ada"), (OTHER_PUBLICATION, "Blog")))
    hashnode, _ = provider(routes)

    with pytest.raises(ProviderRejectedError) as raised:
        await hashnode.connect(ConnectRequest(credentials={"api_key": SecretStr(CREDENTIAL)}))

    assert raised.value.code == "hashnode_publication_required"
    assert PUBLICATION in raised.value.message
    assert OTHER_PUBLICATION in raised.value.message


async def test_a_chosen_publication_is_used_and_malformed_or_missing_choices_are_refused() -> None:
    routes = Routes().on(
        "POST", "/", profile((PUBLICATION, "Ada"), (OTHER_PUBLICATION, "Blog")), publication(OTHER_PUBLICATION, "Blog")
    )
    hashnode, server = provider(routes)

    chosen = await hashnode.connect(
        ConnectRequest(credentials={"api_key": SecretStr(CREDENTIAL), "publication_id": SecretStr(OTHER_PUBLICATION)})
    )
    with pytest.raises(ProviderRejectedError) as malformed:
        await hashnode.connect(
            ConnectRequest(credentials={"api_key": SecretStr(CREDENTIAL), "publication_id": SecretStr("not-an-id")})
        )
    with pytest.raises(ProviderRejectedError) as missing:
        await hashnode.connect(ConnectRequest())

    assert chosen.accounts[0].identity.external_id == OTHER_PUBLICATION
    assert server.calls[1].json()["variables"] == {"id": OTHER_PUBLICATION}
    assert malformed.value.code == "hashnode_publication_invalid"
    assert missing.value.code == "hashnode_token_missing"


async def test_an_account_without_publications_is_explained() -> None:
    hashnode, _ = provider(Routes().on("POST", "/", profile()))

    with pytest.raises(ProviderRejectedError) as raised:
        await hashnode.connect(ConnectRequest(credentials={"api_key": SecretStr(CREDENTIAL)}))

    assert raised.value.code == "hashnode_no_publication"


async def test_an_unauthenticated_answer_with_http_200_is_a_rejected_token() -> None:
    routes = Routes().on(
        "POST",
        "/",
        graphql({"me": None}, [{"message": "You must be logged in", "extensions": {"code": "UNAUTHENTICATED"}}]),
    )
    hashnode, _ = provider(routes)

    with pytest.raises(ProviderRejectedError) as raised:
        await hashnode.connect(ConnectRequest(credentials={"api_key": SecretStr(CREDENTIAL)}))

    assert raised.value.code == "hashnode_token_rejected"


async def test_a_publication_without_the_pro_plan_is_rejected_with_a_clear_message() -> None:
    routes = Routes().on("POST", "/", profile((PUBLICATION, "Ada")), failure("FORBIDDEN", PRO_MESSAGE))
    hashnode, _ = provider(routes)

    with pytest.raises(ProviderRejectedError) as raised:
        await hashnode.connect(ConnectRequest(credentials={"api_key": SecretStr(CREDENTIAL)}))

    classified = hashnode.classify_error(raised.value, Stage.CONNECT)
    assert raised.value.code == "hashnode_pro_required"
    assert "Pro plan" in raised.value.message
    assert (classified.error_class, classified.code) == (ErrorClass.REJECTED, "hashnode_pro_required")


async def test_an_unknown_publication_is_reported_as_not_found() -> None:
    routes = Routes().on("POST", "/", profile((PUBLICATION, "Ada")), failure("NOT_FOUND", "Publication not found"))
    hashnode, _ = provider(routes)

    with pytest.raises(ProviderRejectedError) as raised:
        await hashnode.connect(ConnectRequest(credentials={"api_key": SecretStr(CREDENTIAL)}))

    assert raised.value.code == "hashnode_publication_not_found"


async def test_validation_marks_a_dropped_pro_plan_as_rejected_and_a_dead_token_as_auth() -> None:
    routes = Routes().on("POST", "/", failure("FORBIDDEN", "no"), failure("UNAUTHENTICATED", "gone"))
    hashnode, _ = provider(routes)

    with pytest.raises(ProviderRejectedError) as pro:
        await hashnode.validate(account())
    with pytest.raises(ProviderCallError) as dead:
        await hashnode.validate(account())

    assert pro.value.code == "hashnode_pro_required"
    assert hashnode.classify_error(dead.value, Stage.VALIDATE).error_class is ErrorClass.AUTH
    assert await hashnode.refresh(account()) is not None


async def test_publishing_sends_a_publish_post_mutation_with_the_documented_fields() -> None:
    created = graphql(
        {
            "publishPost": {
                "post": {
                    "id": "p1",
                    "slug": "tides",
                    "url": "https://ada.hashnode.dev/tides",
                    "title": "How tides work",
                }
            }
        }
    )
    hashnode, server = provider(Routes().on("POST", "/", created))

    result = await hashnode.publish(account(), UploadHandle(), article_request())

    call = server.calls[0]
    assert "publishPost(input: $input)" in graphql_query(call)
    assert call.headers["authorization"] == f"Bearer {CREDENTIAL}"
    values = sent_input(server)
    assert values == {
        "publicationId": PUBLICATION,
        "title": "How tides work",
        "contentMarkdown": f"[Watch the video]({WATCH})\n\n## Tides\n\nThe moon pulls.",
        "tags": [{"slug": "python", "name": "Python"}, {"slug": "ai-tools", "name": "AI Tools"}],
        "originalArticleURL": "https://motionile.example/s/abc",
        "coverImage": "https://cdn.example.com/cover.png",
    }
    assert (result.external_post_id, result.external_url) == ("p1", "https://ada.hashnode.dev/tides")


async def test_the_native_embed_style_uses_the_configurable_percent_bracket_syntax() -> None:
    created = graphql({"publishPost": {"post": {"id": "p1", "url": "https://ada.hashnode.dev/tides"}}})
    hashnode, server = provider(Routes().on("POST", "/", created))

    await hashnode.publish(
        account(), UploadHandle(), article_request(settings={"status": "published", "embed_style": "native"})
    )

    assert sent_input(server)["contentMarkdown"].startswith(f"%[{WATCH}]\n\n")


async def test_a_draft_uses_create_draft_with_cover_options_and_has_no_public_address() -> None:
    created = graphql({"createDraft": {"draft": {"id": "d1", "slug": "tides", "title": "How tides work"}}})
    hashnode, server = provider(Routes().on("POST", "/", created))

    result = await hashnode.publish(account(), UploadHandle(), article_request(settings={"status": "draft"}))

    assert "createDraft(input: $input)" in graphql_query(server.calls[0])
    values = sent_input(server)
    assert values["coverImageOptions"] == {"coverImageURL": "https://cdn.example.com/cover.png"}
    assert "coverImage" not in values
    assert (result.external_post_id, result.external_url) == ("d1", None)


async def test_a_post_answer_without_an_id_is_ambiguous() -> None:
    hashnode, _ = provider(Routes().on("POST", "/", graphql({"publishPost": {"post": None}})))

    with pytest.raises(ProviderCallError) as raised:
        await hashnode.publish(account(), UploadHandle(), article_request())

    classified = hashnode.classify_error(raised.value, Stage.PUBLISH)
    assert classified.error_class is ErrorClass.TRANSIENT
    assert classified.ambiguous


@pytest.mark.parametrize(
    ("code", "message", "error_class", "expected_code", "ambiguous"),
    [
        ("UNAUTHENTICATED", "You must be logged in", ErrorClass.AUTH, "hashnode_unauthenticated", False),
        ("FORBIDDEN", "You lack the role", ErrorClass.REJECTED, "hashnode_forbidden", False),
        ("FORBIDDEN", PRO_MESSAGE, ErrorClass.REJECTED, "hashnode_pro_required", False),
        ("NOT_FOUND", "Publication missing", ErrorClass.VALIDATION, "hashnode_not_found", False),
        ("BAD_USER_INPUT", "Title too long", ErrorClass.VALIDATION, "hashnode_invalid_input", False),
        ("INTERNAL_SERVER_ERROR", "oops", ErrorClass.TRANSIENT, "hashnode_internal_error", True),
    ],
)
async def test_errors_that_arrive_as_http_200_are_classified_by_their_extension_code(
    code: str, message: str, error_class: ErrorClass, expected_code: str, ambiguous: bool
) -> None:
    hashnode, server = provider(Routes().on("POST", "/", failure(code, message)))

    with pytest.raises((ProviderCallError, ProviderRejectedError)) as raised:
        await hashnode.publish(account(), UploadHandle(), article_request())

    classified = hashnode.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.code, classified.ambiguous) == (error_class, expected_code, ambiguous)
    assert len(server.made("POST")) == 1


@pytest.mark.parametrize(
    ("response", "error_class", "ambiguous"),
    [
        (httpx.Response(429, headers={"Retry-After": "20"}), ErrorClass.RATE_LIMITED, False),
        (httpx.Response(502, text="bad gateway"), ErrorClass.TRANSIENT, True),
        (httpx.Response(503, text="down"), ErrorClass.TRANSIENT, True),
        (httpx.Response(200, text="<html>not graphql</html>"), ErrorClass.TRANSIENT, True),
    ],
)
async def test_http_level_failures_after_a_mutation_are_rate_limits_or_ambiguous(
    response: httpx.Response, error_class: ErrorClass, ambiguous: bool
) -> None:
    hashnode, server = provider(Routes().on("POST", "/", response))

    with pytest.raises(ProviderCallError) as raised:
        await hashnode.publish(account(), UploadHandle(), article_request())

    classified = hashnode.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (error_class, ambiguous)
    assert len(server.made("POST")) == 1


async def test_a_timeout_after_the_mutation_is_ambiguous_and_the_mutation_is_not_repeated() -> None:
    hashnode, server = provider(Routes().on("POST", "/", httpx.ReadTimeout("slow")))

    with pytest.raises(httpx.ReadTimeout) as raised:
        await hashnode.publish(account(), UploadHandle(), article_request())

    classified = hashnode.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)
    assert len(server.made("POST")) == 1


async def test_a_request_over_the_hundred_kilobyte_cap_is_refused_without_sending_it() -> None:
    hashnode, server = provider()
    request = article_request(article={"markdown": "x" * 100_001})

    with pytest.raises(ProviderCallError) as raised:
        await hashnode.publish(account(), UploadHandle(), request)

    classified = hashnode.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.code) == (ErrorClass.VALIDATION, "hashnode_body_too_large")
    assert server.calls == []


async def test_a_redirect_from_the_retired_host_cannot_leave_the_allowlist() -> None:
    redirect = httpx.Response(301, headers={"location": "https://hashnode.com/announcements/graphql-api"})
    hashnode, server = provider(Routes().on("POST", "/", redirect))

    with pytest.raises(OutboundRequestBlockedError) as raised:
        await hashnode.publish(account(), UploadHandle(), article_request())

    classified = hashnode.classify_error(raised.value, Stage.PUBLISH)
    assert classified.code == "outbound_blocked"
    assert len(server.calls) == 1


async def test_the_token_never_appears_in_a_classified_error_message() -> None:
    echo = failure("BAD_USER_INPUT", f"Invalid header Authorization: Bearer {CREDENTIAL} was sent")
    hashnode, _ = provider(Routes().on("POST", "/", echo))

    with pytest.raises(ProviderCallError) as raised:
        await hashnode.publish(account(), UploadHandle(), article_request())

    assert CREDENTIAL not in raised.value.message
    assert CREDENTIAL not in hashnode.classify_error(raised.value, Stage.PUBLISH).message


def test_tags_become_unique_slugs_capped_at_fifteen() -> None:
    tags = (*(f"Tag {number}" for number in range(20)), "tag 1")

    cleaned = hashnode_tags(tags)

    assert len(cleaned) == 15
    assert cleaned[0] == {"slug": "tag-0", "name": "Tag 0"}


def recent_listing(posts: list[dict[str, object]], drafts: list[dict[str, object]] | None = None) -> httpx.Response:
    return graphql(
        {
            "publication": {
                "posts": {"edges": [{"node": node} for node in posts]},
                "drafts": {"edges": [{"node": node} for node in drafts or []]},
            }
        }
    )


def window() -> StatusQuery:
    return StatusQuery(NOW - timedelta(minutes=1), NOW + timedelta(minutes=1), title="How tides work")


async def test_the_status_lookup_matches_a_post_by_title_and_time() -> None:
    posts: list[dict[str, object]] = [
        {
            "id": "old",
            "title": "How tides work",
            "url": "https://ada.hashnode.dev/old",
            "publishedAt": "2026-09-01T00:00:00.000Z",
        },
        {
            "id": "new",
            "title": "How tides work",
            "url": "https://ada.hashnode.dev/new",
            "publishedAt": "2026-11-02T12:00:10.000Z",
        },
    ]
    hashnode, server = provider(Routes().on("POST", "/", recent_listing(posts)))

    status = await hashnode.fetch_status(account(), window())

    assert (status.state, status.external_post_id, status.external_url) == (
        PostState.PUBLISHED,
        "new",
        "https://ada.hashnode.dev/new",
    )
    assert server.calls[0].json()["variables"] == {"id": PUBLICATION}


async def test_the_status_lookup_finds_a_draft_by_title_and_update_time() -> None:
    drafts: list[dict[str, object]] = [{"id": "d9", "title": "How tides work", "updatedAt": "2026-11-02T12:00:05.000Z"}]
    hashnode, _ = provider(Routes().on("POST", "/", recent_listing([], drafts)))

    status = await hashnode.fetch_status(account(), window())

    assert (status.state, status.external_post_id, status.external_url) == (PostState.PUBLISHED, "d9", None)


async def test_a_miss_inside_the_query_cache_delay_is_inconclusive_and_after_it_is_not_found() -> None:
    early, _ = provider(Routes().on("POST", "/", recent_listing([])), at=NOW + timedelta(minutes=1, seconds=10))
    late, _ = provider(Routes().on("POST", "/", recent_listing([])), at=NOW + timedelta(minutes=1, seconds=40))

    inconclusive = await early.fetch_status(account(), window())
    conclusive = await late.fetch_status(account(), window())

    assert inconclusive.state is PostState.PROCESSING
    assert inconclusive.detail == "hashnode_cache_window"
    assert conclusive.state is PostState.NOT_FOUND


async def test_a_stored_publication_that_is_not_an_object_id_is_refused_before_any_request() -> None:
    hashnode, server = provider()
    broken = AccountContext(
        account_id=ACCOUNT,
        external_account_id="x",
        tokens=TokenSet(access_token=SecretStr(CREDENTIAL), extra={"publication_id": "../etc"}),
    )

    with pytest.raises(ProviderRejectedError):
        await hashnode.fetch_status(broken, window())

    assert server.calls == []
