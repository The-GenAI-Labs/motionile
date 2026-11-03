import html
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from urllib.parse import quote, urlencode

import orjson
from pydantic import Field

from motionile.core.clock import Clock, SystemClock
from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.providers.article_content import (
    ArticleContent,
    EmbedStyle,
    article_from,
    youtube_embed_url,
    youtube_video_id,
    youtube_watch_url,
)
from motionile.modules.publishing.providers.base import (
    AccountContext,
    AccountDraft,
    AccountIdentity,
    AuthorizationRequest,
    ConnectRequest,
    ConnectResult,
    JsonValue,
    OAuthPublisherProvider,
    PostState,
    ProviderConfig,
    ProviderDescriptor,
    ProviderHttp,
    PublishRequest,
    PublishResult,
    StatusQuery,
    StatusResult,
    TokenSet,
    UploadHandle,
    ValidationResult,
)
from motionile.modules.publishing.providers.errors import (
    ClassifiedError,
    ErrorClass,
    ErrorRule,
    ProviderRejectedError,
    Stage,
    safe_detail,
)
from motionile.modules.publishing.providers.external_urls import safe_external_url
from motionile.modules.publishing.providers.google import (
    GoogleModel,
    authorization_url,
    bearer,
    error_from_response,
    exchange_code,
    parse_model,
    refresh_tokens,
    verify_scopes,
    wait_until_quota_reset,
    with_retry_after,
)
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets
from motionile.modules.publishing.providers.registry import provider_registry

API_BASE: Final = "https://www.googleapis.com/blogger/v3"
MAX_LABELS: Final = 20
MAX_LISTED_POSTS: Final = 50
MATCH_SLACK: Final = timedelta(minutes=10)
HTTP_OK: Final = 200
HTTP_NOT_FOUND: Final = 404
TAG_PATTERN: Final = re.compile(r"<[^>]*>")
LISTED_STATUSES: Final = ("DRAFT", "LIVE", "SCHEDULED")
DAILY_QUOTA_CODES: Final = frozenset({"quota_exceeded"})

BLOGGER_ERROR_RULES: Final[tuple[ErrorRule, ...]] = (
    ErrorRule(ErrorClass.AUTH, "token_revoked", platform_codes=frozenset({"invalid_grant"})),
    ErrorRule(
        ErrorClass.RATE_LIMITED,
        "quota_exceeded",
        platform_codes=frozenset({"quotaExceeded", "dailyLimitExceeded"}),
    ),
    ErrorRule(
        ErrorClass.RATE_LIMITED,
        "rate_limit_exceeded",
        platform_codes=frozenset(
            {"rateLimitExceeded", "userRateLimitExceeded", "RATE_LIMIT_EXCEEDED", "RESOURCE_EXHAUSTED"}
        ),
    ),
    ErrorRule(ErrorClass.AUTH, "unauthorized", platform_codes=frozenset({"authError", "UNAUTHENTICATED"})),
    ErrorRule(ErrorClass.AUTH, "permission_denied", status_codes=frozenset({403})),
    ErrorRule(ErrorClass.VALIDATION, "not_found", status_codes=frozenset({404})),
)


class Blog(GoogleModel):
    id: str
    name: str | None = None
    url: str | None = None


class BlogList(GoogleModel):
    items: list[Blog] = Field(default_factory=list[Blog])


class Post(GoogleModel):
    id: str
    title: str | None = None
    url: str | None = None
    status: str | None = None
    published: datetime | None = None
    updated: datetime | None = None


class PostList(GoogleModel):
    items: list[Post] = Field(default_factory=list[Post])


@dataclass(frozen=True, slots=True)
class PostBody:
    title: str
    content: str
    labels: tuple[str, ...]
    draft: bool


def plain_name(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(html.unescape(TAG_PATTERN.sub("", value)).split())
    return cleaned or None


def identity_of(blog: Blog) -> AccountIdentity:
    metadata: dict[str, JsonValue] = {}
    blog_url = safe_external_url(blog.url)
    if blog_url:
        metadata["blogUrl"] = blog_url
    return AccountIdentity(
        external_id=blog.id,
        handle=blog_url,
        display_name=plain_name(blog.name),
        account_type="blog",
        metadata=metadata,
    )


def video_block(content: ArticleContent) -> str:
    embed = content.embed_url
    if embed is None:
        return ""
    video_id = youtube_video_id(embed)
    safe_title = html.escape(content.title, quote=True)
    if video_id is None:
        return f'<p><a href="{html.escape(embed, quote=True)}">Watch the video</a></p>'
    watch = html.escape(youtube_watch_url(video_id), quote=True)
    link = f'<p><a href="{watch}">Watch on YouTube</a></p>'
    if content.embed_style is EmbedStyle.LINK:
        return link
    frame = (
        f'<iframe width="560" height="315" src="{html.escape(youtube_embed_url(video_id), quote=True)}" '
        f'title="{safe_title}" frameborder="0" '
        'allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" '
        'referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe>'
    )
    return f"<p>{frame}</p>{link}"


def cover_block(content: ArticleContent, body: str) -> str:
    if content.cover_url is None or content.cover_url in body:
        return ""
    source = html.escape(content.cover_url, quote=True)
    alt = html.escape(content.title, quote=True)
    return f'<p><img src="{source}" alt="{alt}" /></p>'


def post_body_of(request: PublishRequest) -> PostBody:
    content = article_from(request)
    body = content.require_html()
    return PostBody(
        title=content.title,
        content=f"{cover_block(content, body)}{video_block(content)}{body}",
        labels=content.tags[:MAX_LABELS],
        draft=not content.publish,
    )


def status_detail(post: Post) -> str | None:
    return safe_detail(post.status.lower()) if post.status else None


def matches_query(post: Post, query: StatusQuery) -> bool:
    moment = post.published or post.updated
    if moment is None or post.title != query.title:
        return False
    return query.window_start - MATCH_SLACK <= moment <= query.window_end + MATCH_SLACK


@provider_registry.register
class BloggerProvider(OAuthPublisherProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.BLOGGER,
        kind=ConnectionKind.OAUTH,
        allowed_hosts=("accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com", "blogger.googleapis.com"),
        uses_pkce=True,
        selects_account=True,
        revocable=False,
    )
    error_rules = BLOGGER_ERROR_RULES

    def __init__(self, config: ProviderConfig, http: ProviderHttp) -> None:
        super().__init__(config, http)
        self.http = RedactingHttp(http, client_secrets(config))
        self.clock: Clock = SystemClock()

    def authorization_url(self, request: AuthorizationRequest) -> str:
        return authorization_url(self.config, request)

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        tokens = await exchange_code(self.http, self.config, request, self.clock)
        verify_scopes(
            tokens.scopes,
            request.scopes,
            missing_code="blogger_scopes_missing",
            unexpected_code="blogger_scopes_unexpected",
        )
        if tokens.refresh_token is None:
            raise ProviderRejectedError(
                "blogger_refresh_token_missing", "Blogger did not allow Motionile to stay connected."
            )
        blogs = await self._blogs(tokens)
        if not blogs:
            raise ProviderRejectedError("blogger_blog_required", "This Google account has no Blogger blog.")
        return ConnectResult(tuple(AccountDraft(identity_of(blog), tokens) for blog in blogs))

    async def refresh(self, context: AccountContext) -> TokenSet:
        return await refresh_tokens(self.http, self.config, context.tokens, self.clock)

    async def validate(self, context: AccountContext) -> ValidationResult:
        blogs = await self._blogs(context.tokens)
        blog = next((item for item in blogs if item.id == context.external_account_id), None)
        if blog is None:
            raise ProviderRejectedError("blogger_blog_missing", "The connected blog is not reachable.")
        return ValidationResult(identity=identity_of(blog), scopes=context.scopes)

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        del handle
        body = post_body_of(request)
        payload: dict[str, JsonValue] = {
            "kind": "blogger#post",
            "blog": {"id": context.external_account_id},
            "title": body.title,
            "content": body.content,
        }
        if body.labels:
            payload["labels"] = list(body.labels)
        query = urlencode({"isDraft": "true" if body.draft else "false"})
        response = await self.http.request(
            "POST",
            f"{API_BASE}/blogs/{quote(context.external_account_id, safe='')}/posts?{query}",
            headers={**bearer(context.tokens), "Content-Type": "application/json; charset=UTF-8"},
            content=orjson.dumps(payload),
        )
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        post = parse_model(response, Post)
        state: dict[str, JsonValue] = {"postId": post.id, "draft": body.draft}
        if post.status:
            state["status"] = post.status
        return PublishResult(external_post_id=post.id, external_url=safe_external_url(post.url), state=state)

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        if query.external_post_id is not None:
            return await self._post_status(context, query.external_post_id)
        if not query.title:
            return StatusResult(PostState.NOT_FOUND, detail="no_marker")
        params: list[tuple[str, str]] = [
            ("startDate", (query.window_start - MATCH_SLACK).isoformat()),
            ("fetchBodies", "false"),
            ("orderBy", "published"),
            ("maxResults", str(MAX_LISTED_POSTS)),
            *(("status", item) for item in LISTED_STATUSES),
        ]
        response = await self.http.request(
            "GET",
            f"{API_BASE}/blogs/{quote(context.external_account_id, safe='')}/posts?{urlencode(params)}",
            headers=bearer(context.tokens),
        )
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        matches = [post for post in parse_model(response, PostList).items if matches_query(post, query)]
        if len(matches) == 1:
            return StatusResult(
                PostState.PUBLISHED, matches[0].id, safe_external_url(matches[0].url), detail=status_detail(matches[0])
            )
        return StatusResult(PostState.NOT_FOUND, detail="ambiguous_match" if matches else None)

    def classify_error(self, error: Exception, stage: Stage) -> ClassifiedError:
        classified = super().classify_error(error, stage)
        if classified.code in DAILY_QUOTA_CODES:
            return with_retry_after(classified, wait_until_quota_reset(self.clock.now()))
        return classified

    async def _blogs(self, tokens: TokenSet) -> list[Blog]:
        response = await self.http.request("GET", f"{API_BASE}/users/self/blogs", headers=bearer(tokens))
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        return parse_model(response, BlogList).items

    async def _post_status(self, context: AccountContext, post_id: str) -> StatusResult:
        response = await self.http.request(
            "GET",
            f"{API_BASE}/blogs/{quote(context.external_account_id, safe='')}/posts/{quote(post_id, safe='')}",
            headers=bearer(context.tokens),
        )
        if response.status_code == HTTP_NOT_FOUND:
            return StatusResult(PostState.NOT_FOUND)
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        post = parse_model(response, Post)
        return StatusResult(PostState.PUBLISHED, post.id, safe_external_url(post.url), detail=status_detail(post))
