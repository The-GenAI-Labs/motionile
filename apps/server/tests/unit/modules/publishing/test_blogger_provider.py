from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, parse_qsl, urlsplit
from uuid import UUID

import httpx
import pytest
from pydantic import SecretStr
from tests.fakes.google_http import FakeGoogle, json_reply

from motionile.core.clock import FrozenClock
from motionile.modules.publishing import Platform
from motionile.modules.publishing.providers import (
    AccountContext,
    AuthorizationRequest,
    BloggerProvider,
    ClientCredentials,
    ConnectRequest,
    ErrorClass,
    JsonValue,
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
)
from motionile.modules.publishing.scopes import scopes_for

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
TARGET = UUID("01939a5e-0000-7000-8000-0000000000f1")
ACCOUNT = UUID("01939a5e-0000-7000-8000-0000000000f3")
ACCESS = "ya29.a0AfH6SMBbloggeraccesstoken0123456789"
REFRESH = "1//0gBloggerRefreshToken0123456789abcdef"
APP_KEY = "blogger-client-secret-0123456789"
REDIRECT = "https://api.motionile.test/v1/publishing/oauth/blogger/callback"
YOUTUBE_REDIRECT = "https://api.motionile.test/v1/publishing/oauth/youtube/callback"
SCOPES = scopes_for(Platform.BLOGGER)
YOUTUBE_SCOPES = scopes_for(Platform.YOUTUBE)
BLOG_ID = "1111111111"
EXCHANGE_URL = "https://oauth2.googleapis.com/token"
BLOGS_URL = "https://www.googleapis.com/blogger/v3/users/self/blogs"
POSTS_URL = f"https://www.googleapis.com/blogger/v3/blogs/{BLOG_ID}/posts"
VIDEO_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
SHARE_URL = "https://motionile.test/share/abc123"

BLOG_LIST = {
    "kind": "blogger#blogList",
    "items": [
        {
            "kind": "blogger#blog",
            "id": BLOG_ID,
            "name": "My <b>Science</b> &amp; Blog",
            "url": "https://sci.blogspot.com/",
        },
        {"kind": "blogger#blog", "id": "2222222222", "name": "Second", "url": "https://second.blogspot.com/"},
    ],
}


def token_reply(scopes: tuple[str, ...] = SCOPES, *, refresh: bool = True) -> httpx.Response:
    body: dict[str, JsonValue] = {
        "access_token": ACCESS,
        "expires_in": 3599,
        "scope": " ".join(scopes),
        "token_type": "Bearer",
    }
    if refresh:
        body["refresh_token"] = REFRESH
    return json_reply(200, body)


def make_provider(fake: FakeGoogle) -> BloggerProvider:
    config = ProviderConfig(
        platform=Platform.BLOGGER,
        client=ClientCredentials("blogger-client-1", SecretStr(APP_KEY)),
        redirect_uri=REDIRECT,
    )
    provider = BloggerProvider(config, fake.client(BloggerProvider.descriptor.allowed_hosts or ()))
    provider.clock = FrozenClock(NOW)
    return provider


def make_context() -> AccountContext:
    return AccountContext(
        account_id=ACCOUNT,
        external_account_id=BLOG_ID,
        tokens=TokenSet(access_token=SecretStr(ACCESS), refresh_token=SecretStr(REFRESH), scopes=SCOPES),
        account_type="blog",
        scopes=SCOPES,
    )


def article_request(
    *,
    settings: dict[str, JsonValue] | None = None,
    embed_url: str | None = VIDEO_URL,
    article: dict[str, JsonValue] | None = None,
    hashtags: tuple[str, ...] = ("science", "#physics"),
) -> PublishRequest:
    return PublishRequest(
        target_id=TARGET,
        title="How rainbows form",
        hashtags=hashtags,
        article={"html": "<h2>Light</h2><p>Sunlight bends.</p>", "markdown": "## Light"}
        if article is None
        else article,
        embed_url=embed_url,
        settings=settings or {},
    )


def post_body(**changes: object) -> dict[str, object]:
    return {
        "kind": "blogger#post",
        "id": "9001",
        "blog": {"id": BLOG_ID},
        "title": "How rainbows form",
        "url": "https://sci.blogspot.com/2026/11/how-rainbows-form.html",
        "status": "LIVE",
        "published": "2026-11-02T12:01:00+00:00",
        "updated": "2026-11-02T12:01:00+00:00",
        **changes,
    }


def error_reply(status: int, reason: str | None, message: str = "The platform said no.") -> httpx.Response:
    errors = [{"domain": "global", "reason": reason}] if reason else []
    return json_reply(status, {"error": {"code": status, "message": message, "errors": errors}})


def test_the_descriptor_lists_exact_hosts_and_keeps_the_revocation_to_the_user() -> None:
    descriptor = BloggerProvider.descriptor

    assert descriptor.platform is Platform.BLOGGER
    assert descriptor.uses_pkce
    assert descriptor.selects_account
    assert not descriptor.revocable
    assert descriptor.allowed_hosts == (
        "accounts.google.com",
        "oauth2.googleapis.com",
        "www.googleapis.com",
        "blogger.googleapis.com",
    )


def test_the_authorization_url_requests_only_the_blogger_scope() -> None:
    provider = make_provider(FakeGoogle())

    url = provider.authorization_url(
        AuthorizationRequest(state="state-2", redirect_uri=REDIRECT, scopes=SCOPES, code_challenge="challenge-2")
    )

    query = parse_qs(urlsplit(url).query)
    assert query["scope"] == ["https://www.googleapis.com/auth/blogger"]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["code_challenge_method"] == ["S256"]
    assert "include_granted_scopes" not in query
    assert "youtube" not in url


async def test_connecting_offers_every_blog_for_selection_and_reads_plain_names() -> None:
    fake = FakeGoogle()
    fake.on("POST", EXCHANGE_URL, token_reply())
    fake.on("GET", BLOGS_URL, json_reply(200, BLOG_LIST))
    provider = make_provider(fake)

    result = await provider.connect(
        ConnectRequest(scopes=SCOPES, code="code-2", redirect_uri=REDIRECT, code_verifier=SecretStr("verifier-2"))
    )

    assert fake.calls("POST")[0].form["code_verifier"] == "verifier-2"
    assert fake.calls("GET")[0].headers["authorization"] == f"Bearer {ACCESS}"
    assert [draft.identity.external_id for draft in result.accounts] == [BLOG_ID, "2222222222"]
    first = result.accounts[0].identity
    assert first.display_name == "My Science & Blog"
    assert first.handle == "https://sci.blogspot.com/"
    assert first.account_type == "blog"
    assert first.avatar_url is None
    assert first.metadata == {"blogUrl": "https://sci.blogspot.com/"}
    assert result.accounts[0].tokens is result.accounts[1].tokens
    assert result.accounts[0].tokens.expires_at == NOW + timedelta(seconds=3599)
    assert result.accounts[0].tokens.scopes == SCOPES


@pytest.mark.parametrize(
    ("granted", "refresh", "code"),
    [
        ((), True, "blogger_scopes_missing"),
        ((*SCOPES, *YOUTUBE_SCOPES), True, "blogger_scopes_unexpected"),
        ((*SCOPES, "https://www.googleapis.com/auth/blogger.readonly"), True, "blogger_scopes_unexpected"),
        (SCOPES, False, "blogger_refresh_token_missing"),
    ],
)
async def test_connecting_rejects_unexpected_scopes_and_missing_refresh_tokens(
    granted: tuple[str, ...], refresh: bool, code: str
) -> None:
    fake = FakeGoogle()
    fake.on("POST", EXCHANGE_URL, token_reply(granted, refresh=refresh))

    with pytest.raises(ProviderRejectedError) as raised:
        await make_provider(fake).connect(ConnectRequest(scopes=SCOPES, code="c", redirect_uri=REDIRECT))

    assert raised.value.code == code
    assert fake.calls("GET") == []


async def test_a_google_account_without_blogs_cannot_connect() -> None:
    fake = FakeGoogle()
    fake.on("POST", EXCHANGE_URL, token_reply())
    fake.on("GET", BLOGS_URL, json_reply(200, {"kind": "blogger#blogList"}))

    with pytest.raises(ProviderRejectedError) as raised:
        await make_provider(fake).connect(ConnectRequest(scopes=SCOPES, code="c", redirect_uri=REDIRECT))

    assert raised.value.code == "blogger_blog_required"


async def test_refreshing_posts_the_refresh_token_and_keeps_it() -> None:
    fake = FakeGoogle()
    fake.on(
        "POST",
        EXCHANGE_URL,
        json_reply(200, {"access_token": "ya29.a0AfH6SMBfreshbloggertoken0123456789", "expires_in": 3000}),
    )

    tokens = await make_provider(fake).refresh(make_context())

    assert fake.calls("POST")[0].form["grant_type"] == "refresh_token"
    assert fake.calls("POST")[0].form["refresh_token"] == REFRESH
    assert tokens.refresh_token is not None
    assert tokens.refresh_token.get_secret_value() == REFRESH
    assert tokens.scopes == SCOPES
    assert tokens.expires_at == NOW + timedelta(seconds=3000)


async def test_validating_finds_the_chosen_blog_or_rejects_it() -> None:
    fake = FakeGoogle()
    fake.on("GET", BLOGS_URL, json_reply(200, BLOG_LIST))
    provider = make_provider(fake)

    found = await provider.validate(make_context())

    assert found.identity.external_id == BLOG_ID
    other = AccountContext(account_id=ACCOUNT, external_account_id="404", tokens=make_context().tokens, scopes=SCOPES)
    with pytest.raises(ProviderRejectedError) as raised:
        await provider.validate(other)
    assert raised.value.code == "blogger_blog_missing"


async def test_revoking_is_left_to_the_user_because_google_revokes_the_whole_project() -> None:
    fake = FakeGoogle()

    await make_provider(fake).revoke(make_context())

    assert fake.requests == []


async def test_a_draft_is_created_by_default_with_the_video_embedded_and_labels() -> None:
    fake = FakeGoogle()
    fake.on("POST", POSTS_URL, json_reply(200, post_body(status="DRAFT", url=None)))

    result = await make_provider(fake).publish(make_context(), UploadHandle(), article_request())

    call = fake.calls("POST")[0]
    assert call.path == POSTS_URL
    assert call.query == {"isDraft": "true"}
    assert call.headers["authorization"] == f"Bearer {ACCESS}"
    assert call.headers["content-type"] == "application/json; charset=UTF-8"
    body = call.json()
    assert body["kind"] == "blogger#post"
    assert body["blog"] == {"id": BLOG_ID}
    assert body["title"] == "How rainbows form"
    assert body["labels"] == ["science", "physics"]
    content = body["content"]
    assert '<iframe width="560" height="315" src="https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"' in content
    assert 'title="How rainbows form"' in content
    assert "allowfullscreen" in content
    assert 'referrerpolicy="strict-origin-when-cross-origin"' in content
    assert f'<a href="{VIDEO_URL}">Watch on YouTube</a>' in content
    assert content.endswith("<h2>Light</h2><p>Sunlight bends.</p>")
    assert (result.external_post_id, result.external_url) == ("9001", None)
    assert result.state == {"postId": "9001", "draft": True, "status": "DRAFT"}


async def test_a_published_post_returns_its_public_address() -> None:
    fake = FakeGoogle()
    fake.on("POST", POSTS_URL, json_reply(200, post_body()))

    result = await make_provider(fake).publish(
        make_context(), UploadHandle(), article_request(settings={"status": "published"})
    )

    assert fake.calls("POST")[0].query == {"isDraft": "false"}
    assert result.external_url == "https://sci.blogspot.com/2026/11/how-rainbows-form.html"
    assert result.state["draft"] is False


async def test_the_link_style_replaces_the_iframe_with_a_plain_link() -> None:
    fake = FakeGoogle()
    fake.on("POST", POSTS_URL, json_reply(200, post_body()))

    await make_provider(fake).publish(make_context(), UploadHandle(), article_request(settings={"embed_style": "link"}))

    content = fake.calls("POST")[0].json()["content"]
    assert "<iframe" not in content
    assert f'<a href="{VIDEO_URL}">Watch on YouTube</a>' in content


async def test_an_address_that_is_not_a_youtube_video_becomes_a_watch_link() -> None:
    fake = FakeGoogle()
    fake.on("POST", POSTS_URL, json_reply(200, post_body()))

    await make_provider(fake).publish(make_context(), UploadHandle(), article_request(embed_url=SHARE_URL))

    content = fake.calls("POST")[0].json()["content"]
    assert "<iframe" not in content
    assert f'<a href="{SHARE_URL}">Watch the video</a>' in content


async def test_a_cover_image_is_prepended_unless_the_article_already_has_it() -> None:
    cover = "https://cdn.motionile.test/cover.png"
    fake = FakeGoogle()
    fake.on("POST", POSTS_URL, json_reply(200, post_body()))
    provider = make_provider(fake)

    await provider.publish(
        make_context(),
        UploadHandle(),
        article_request(embed_url=None, article={"html": "<p>Body</p>", "coverImageUrl": cover}),
    )
    await provider.publish(
        make_context(),
        UploadHandle(),
        article_request(
            embed_url=None, article={"html": f'<p><img src="{cover}"></p><p>Body</p>', "coverImageUrl": cover}
        ),
    )

    first, second = (call.json()["content"] for call in fake.calls("POST"))
    assert first == f'<p><img src="{cover}" alt="How rainbows form" /></p><p>Body</p>'
    assert second == f'<p><img src="{cover}"></p><p>Body</p>'


async def test_labels_are_capped_and_omitted_when_there_are_none() -> None:
    fake = FakeGoogle()
    fake.on("POST", POSTS_URL, json_reply(200, post_body()))
    provider = make_provider(fake)

    await provider.publish(
        make_context(), UploadHandle(), article_request(hashtags=tuple(f"tag{index}" for index in range(30)))
    )
    await provider.publish(make_context(), UploadHandle(), article_request(hashtags=()))

    first, second = (call.json() for call in fake.calls("POST"))
    assert len(first["labels"]) == 20
    assert "labels" not in second


async def test_an_article_without_html_or_a_valid_status_is_a_validation_failure() -> None:
    provider = make_provider(FakeGoogle())

    with pytest.raises(ProviderCallError) as without_html:
        await provider.publish(make_context(), UploadHandle(), article_request(article={"markdown": "# only"}))
    with pytest.raises(ProviderCallError) as bad_status:
        await provider.publish(make_context(), UploadHandle(), article_request(settings={"status": "scheduled"}))

    assert provider.classify_error(without_html.value, Stage.PUBLISH).error_class is ErrorClass.VALIDATION
    assert provider.classify_error(bad_status.value, Stage.PUBLISH).error_class is ErrorClass.VALIDATION


async def test_a_timeout_after_the_request_was_sent_is_ambiguous_and_never_retried() -> None:
    fake = FakeGoogle()
    fake.on("POST", POSTS_URL, httpx.ReadTimeout("no answer"))
    provider = make_provider(fake)

    with pytest.raises(httpx.ReadTimeout) as raised:
        await provider.publish(make_context(), UploadHandle(), article_request())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    assert (classified.error_class, classified.ambiguous) == (ErrorClass.TRANSIENT, True)
    assert len(fake.calls("POST")) == 1


async def test_a_post_that_is_not_confirmed_with_a_post_resource_is_ambiguous() -> None:
    fake = FakeGoogle()
    fake.on("POST", POSTS_URL, httpx.Response(200, content=b"<html>ok</html>"))
    provider = make_provider(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(make_context(), UploadHandle(), article_request())

    assert provider.classify_error(raised.value, Stage.PUBLISH).ambiguous


async def test_the_status_of_a_known_post_is_read_by_id() -> None:
    fake = FakeGoogle()
    fake.on("GET", f"{POSTS_URL}/9001", json_reply(200, post_body(status="DRAFT")))

    result = await make_provider(fake).fetch_status(
        make_context(), StatusQuery(window_start=NOW, window_end=NOW, external_post_id="9001")
    )

    assert (result.state, result.external_post_id, result.detail) == (PostState.PUBLISHED, "9001", "draft")


async def test_a_deleted_post_is_not_found() -> None:
    fake = FakeGoogle()
    fake.on("GET", f"{POSTS_URL}/9001", error_reply(404, "notFound"))

    result = await make_provider(fake).fetch_status(
        make_context(), StatusQuery(window_start=NOW, window_end=NOW, external_post_id="9001")
    )

    assert result.state is PostState.NOT_FOUND


QUERY = StatusQuery(window_start=NOW, window_end=NOW + timedelta(minutes=30), title="How rainbows form")


async def test_an_unknown_outcome_is_found_by_listing_recent_posts_and_matching_the_title() -> None:
    fake = FakeGoogle()
    old = post_body(id="8000", published="2026-10-01T09:00:00+00:00", updated="2026-10-01T09:00:00+00:00")
    other = post_body(id="8001", title="Another post")
    fake.on("GET", POSTS_URL, json_reply(200, {"kind": "blogger#postList", "items": [old, other, post_body()]}))

    result = await make_provider(fake).fetch_status(make_context(), QUERY)

    call = fake.calls("GET")[0]
    pairs = parse_qsl(urlsplit(call.url).query)
    assert ("startDate", (NOW - timedelta(minutes=10)).isoformat()) in pairs
    assert ("fetchBodies", "false") in pairs
    assert ("orderBy", "published") in pairs
    assert [value for name, value in pairs if name == "status"] == ["DRAFT", "LIVE", "SCHEDULED"]
    assert (result.state, result.external_post_id) == (PostState.PUBLISHED, "9001")
    assert result.external_url == "https://sci.blogspot.com/2026/11/how-rainbows-form.html"
    assert result.detail == "live"


@pytest.mark.parametrize(
    ("items", "detail"),
    [
        ([], None),
        ([post_body(title="Other")], None),
        ([post_body(published=None, updated="2026-11-03T09:00:00+00:00")], None),
        ([post_body(published=None, updated=None)], None),
        ([post_body(), post_body(id="9002")], "ambiguous_match"),
    ],
)
async def test_a_listing_without_one_conclusive_match_is_not_found(
    items: list[dict[str, object]], detail: str | None
) -> None:
    fake = FakeGoogle()
    fake.on("GET", POSTS_URL, json_reply(200, {"kind": "blogger#postList", "items": items}))

    result = await make_provider(fake).fetch_status(make_context(), QUERY)

    assert result.state is PostState.NOT_FOUND
    assert result.detail == detail


async def test_a_draft_without_a_publish_date_is_matched_by_its_update_time() -> None:
    fake = FakeGoogle()
    fake.on(
        "GET",
        POSTS_URL,
        json_reply(200, {"items": [post_body(status="DRAFT", published=None, url=None)]}),
    )

    result = await make_provider(fake).fetch_status(make_context(), QUERY)

    assert (result.state, result.detail) == (PostState.PUBLISHED, "draft")


async def test_a_search_needs_a_title() -> None:
    fake = FakeGoogle()

    result = await make_provider(fake).fetch_status(make_context(), StatusQuery(window_start=NOW, window_end=NOW))

    assert (result.state, result.detail) == (PostState.NOT_FOUND, "no_marker")
    assert fake.requests == []


BLOGGER_CLASSIFICATION = [
    (401, None, ErrorClass.AUTH, "platform_auth"),
    (401, "authError", ErrorClass.AUTH, "unauthorized"),
    (401, "UNAUTHENTICATED", ErrorClass.AUTH, "unauthorized"),
    (400, "invalid_grant", ErrorClass.AUTH, "token_revoked"),
    (403, None, ErrorClass.AUTH, "permission_denied"),
    (403, "forbidden", ErrorClass.AUTH, "permission_denied"),
    (403, "PERMISSION_DENIED", ErrorClass.AUTH, "permission_denied"),
    (403, "quotaExceeded", ErrorClass.RATE_LIMITED, "quota_exceeded"),
    (403, "dailyLimitExceeded", ErrorClass.RATE_LIMITED, "quota_exceeded"),
    (403, "rateLimitExceeded", ErrorClass.RATE_LIMITED, "rate_limit_exceeded"),
    (403, "userRateLimitExceeded", ErrorClass.RATE_LIMITED, "rate_limit_exceeded"),
    (429, "RESOURCE_EXHAUSTED", ErrorClass.RATE_LIMITED, "rate_limit_exceeded"),
    (429, "RATE_LIMIT_EXCEEDED", ErrorClass.RATE_LIMITED, "rate_limit_exceeded"),
    (429, None, ErrorClass.RATE_LIMITED, "platform_rate_limited"),
    (400, None, ErrorClass.VALIDATION, "platform_validation"),
    (400, "invalidArgument", ErrorClass.VALIDATION, "platform_validation"),
    (404, None, ErrorClass.VALIDATION, "not_found"),
    (404, "notFound", ErrorClass.VALIDATION, "not_found"),
    (500, None, ErrorClass.TRANSIENT, "platform_transient"),
    (503, "backendError", ErrorClass.TRANSIENT, "platform_transient"),
    (409, None, ErrorClass.REJECTED, "platform_rejected"),
]


@pytest.mark.parametrize(("status", "reason", "error_class", "code"), BLOGGER_CLASSIFICATION)
def test_blogger_errors_are_classified_by_status_and_reason(
    status: int, reason: str | None, error_class: ErrorClass, code: str
) -> None:
    provider = make_provider(FakeGoogle())

    classified = provider.classify_error(
        ProviderCallError("The platform said no.", status_code=status, platform_code=reason), Stage.PUBLISH
    )

    assert (classified.error_class, classified.code) == (error_class, code)
    assert classified.ambiguous is (error_class is ErrorClass.TRANSIENT)


def test_a_daily_blogger_quota_waits_until_midnight_pacific_time() -> None:
    provider = make_provider(FakeGoogle())

    daily = provider.classify_error(
        ProviderCallError("quota", status_code=403, platform_code="dailyLimitExceeded"), Stage.PUBLISH
    )
    short = provider.classify_error(ProviderCallError("slow", status_code=429), Stage.PUBLISH)

    assert daily.retry_after == timedelta(hours=20)
    assert short.retry_after == timedelta(minutes=15)


async def test_google_error_envelopes_in_the_newer_format_are_read() -> None:
    fake = FakeGoogle()
    fake.on(
        "GET",
        BLOGS_URL,
        json_reply(
            429,
            {
                "error": {
                    "code": 429,
                    "message": "Quota exceeded for quota metric",
                    "status": "RESOURCE_EXHAUSTED",
                    "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "RATE_LIMIT_EXCEEDED"}],
                }
            },
        ),
    )
    provider = make_provider(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.validate(make_context())

    assert raised.value.platform_code == "RATE_LIMIT_EXCEEDED"
    assert provider.classify_error(raised.value, Stage.VALIDATE).error_class is ErrorClass.RATE_LIMITED


async def test_tokens_never_appear_in_blogger_errors_or_results() -> None:
    fake = FakeGoogle()
    fake.on(
        "POST",
        POSTS_URL,
        error_reply(401, "authError", f"Bad credentials: Bearer {ACCESS} access_token={ACCESS}"),
    )
    provider = make_provider(fake)

    with pytest.raises(ProviderCallError) as raised:
        await provider.publish(make_context(), UploadHandle(), article_request())

    classified = provider.classify_error(raised.value, Stage.PUBLISH)
    rendered = " ".join([str(raised.value), classified.message, repr(classified), repr(make_context().tokens)])
    for secret in (ACCESS, REFRESH, APP_KEY):
        assert secret not in rendered


def youtube_provider(fake: FakeGoogle) -> YouTubeProvider:
    config = ProviderConfig(
        platform=Platform.YOUTUBE,
        client=ClientCredentials("youtube-client-1", SecretStr("youtube-client-secret-0123456789")),
        redirect_uri=YOUTUBE_REDIRECT,
    )
    return YouTubeProvider(config, fake.client(YouTubeProvider.descriptor.allowed_hosts or ()))


def test_the_youtube_and_blogger_scope_sets_never_overlap() -> None:
    assert not set(YOUTUBE_SCOPES) & set(SCOPES)
    assert all("/auth/youtube" in scope for scope in YOUTUBE_SCOPES)
    assert SCOPES == ("https://www.googleapis.com/auth/blogger",)


def test_each_authorization_url_carries_only_its_own_platform_scopes() -> None:
    request = AuthorizationRequest(state="s", redirect_uri=REDIRECT, scopes=SCOPES)
    blogger_url = make_provider(FakeGoogle()).authorization_url(request)
    youtube_url = youtube_provider(FakeGoogle()).authorization_url(
        AuthorizationRequest(state="s", redirect_uri=YOUTUBE_REDIRECT, scopes=YOUTUBE_SCOPES)
    )

    blogger_scopes = set(parse_qs(urlsplit(blogger_url).query)["scope"][0].split())
    youtube_scopes = set(parse_qs(urlsplit(youtube_url).query)["scope"][0].split())
    assert blogger_scopes == set(SCOPES)
    assert youtube_scopes == set(YOUTUBE_SCOPES)
    assert "include_granted_scopes" not in blogger_url
    assert "include_granted_scopes" not in youtube_url


async def test_a_blogger_token_that_also_carries_youtube_scopes_is_refused_on_both_connections() -> None:
    combined = (*YOUTUBE_SCOPES, *SCOPES)

    blogger = FakeGoogle()
    blogger.on("POST", EXCHANGE_URL, token_reply(combined))
    with pytest.raises(ProviderRejectedError) as for_blogger:
        await make_provider(blogger).connect(ConnectRequest(scopes=SCOPES, code="c", redirect_uri=REDIRECT))

    youtube = FakeGoogle()
    youtube.on("POST", EXCHANGE_URL, token_reply(combined))
    with pytest.raises(ProviderRejectedError) as for_youtube:
        await youtube_provider(youtube).connect(
            ConnectRequest(scopes=YOUTUBE_SCOPES, code="c", redirect_uri=YOUTUBE_REDIRECT)
        )

    assert for_blogger.value.code == "blogger_scopes_unexpected"
    assert for_youtube.value.code == "youtube_scopes_unexpected"
    assert blogger.calls("GET") == []
    assert youtube.calls("GET") == []
