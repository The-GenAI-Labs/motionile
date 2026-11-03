from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import ClassVar, Final
from urllib.parse import urlencode

from pydantic import Field

from motionile.modules.publishing.domain import ConnectionKind, Platform
from motionile.modules.publishing.providers.base import (
    AccountContext,
    AccountDraft,
    AccountIdentity,
    AuthorizationRequest,
    CheckpointSink,
    ConnectRequest,
    ConnectResult,
    JsonValue,
    PostState,
    ProviderDescriptor,
    ProviderLimits,
    PublishRequest,
    PublishResult,
    StatusQuery,
    StatusResult,
    TokenSet,
    UploadHandle,
    ValidationResult,
)
from motionile.modules.publishing.providers.errors import ErrorClass, ProviderRejectedError
from motionile.modules.publishing.providers.external_urls import safe_external_url
from motionile.modules.publishing.providers.graph import (
    CONTAINER_ERROR,
    LIST_PAGE_SIZE,
    MAX_LIST_PAGES,
    ContainerPhase,
    ContainerReading,
    GraphClient,
    GraphErrorEntry,
    GraphModel,
    GraphProvider,
    ObjectId,
    Paging,
    PublishingQuotaList,
    TokenResponse,
    await_container,
    caption_matches,
    in_window,
    needs_new_container,
    parse_graph_time,
    phase_of,
    signed_pull_url,
    state_text,
    unpublished_outcome,
)
from motionile.modules.publishing.providers.meta_login import authorization_inputs, require_client
from motionile.modules.publishing.providers.registry import provider_registry

THREADS_HOSTS: Final = ("graph.threads.com", "graph.threads.net")
THREADS_ROOT: Final = "https://graph.threads.com"
THREADS_API_VERSION: Final = "v1.0"
AUTHORIZE_URL: Final = "https://threads.com/oauth/authorize"
POLL_DELAYS: Final = (30.0, 30.0, 60.0, 60.0, 60.0, 60.0)
CONTAINER_ID_KEY: Final = "containerId"
DEFAULT_TOKEN_LIFETIME: Final = timedelta(days=60)
DEFAULT_QUOTA_TOTAL: Final = 250
PROFILE_FIELDS: Final = "id,username,name,threads_profile_picture_url"
POST_FIELDS: Final = "id,text,timestamp,permalink,media_type"
MAX_TOPIC_TAG_CHARS: Final = 50
FORBIDDEN_TAG_CHARS: Final = str.maketrans("", "", ".&")
VIDEO_PROCESSING_FAILED: Final = "video_processing_failed"
ASPECT_INVALID: Final = "aspect_ratio_invalid"
AUDIO_INVALID: Final = "audio_channels_invalid"


class ThreadsProfile(GraphModel):
    id: str
    username: str | None = None
    name: str | None = None
    threads_profile_picture_url: str | None = None


class ContainerStatus(GraphModel):
    status: str | None = None
    error_message: str | None = None


class PublishedPost(GraphModel):
    id: str


class PostDetail(GraphModel):
    id: str | None = None
    permalink: str | None = None


class PostItem(GraphModel):
    id: str
    text: str | None = None
    timestamp: str | None = None
    permalink: str | None = None


class PostList(GraphModel):
    data: list[PostItem] = Field(default_factory=list[PostItem])
    paging: Paging | None = None


def reading_of(container: ContainerStatus) -> ContainerReading:
    phase = phase_of(container.status)
    code = container.error_message or CONTAINER_ERROR
    detail = f"Threads could not process the video ({code})." if phase is ContainerPhase.ERROR else None
    return ContainerReading(phase, detail, code)


def topic_tag_of(request: PublishRequest) -> str | None:
    configured = request.settings.get("topic_tag")
    candidate = configured if isinstance(configured, str) else next(iter(request.hashtags), None)
    if candidate is None:
        return None
    tag = candidate.strip().lstrip("#").translate(FORBIDDEN_TAG_CHARS).strip()
    return tag if 0 < len(tag) <= MAX_TOPIC_TAG_CHARS else None


def container_values(request: PublishRequest) -> dict[str, str]:
    values = {"media_type": "VIDEO", "video_url": signed_pull_url(request, "Threads")}
    if request.caption and request.caption.strip():
        values["text"] = request.caption.strip()
    tag = topic_tag_of(request)
    if tag is not None:
        values["topic_tag"] = tag
    if request.settings.get("is_made_with_ai") is True:
        values["is_made_with_ai"] = "true"
    return values


def date_of(value: datetime) -> str:
    return value.date().isoformat()


@provider_registry.register
class ThreadsProvider(GraphProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.THREADS,
        kind=ConnectionKind.OAUTH,
        allowed_hosts=THREADS_HOSTS,
    )
    error_names: ClassVar[Mapping[str, GraphErrorEntry]] = {
        "FAILED_DOWNLOADING_VIDEO": GraphErrorEntry(ErrorClass.TRANSIENT, "media_fetch_failed", definite=True),
        "FAILED_PROCESSING_AUDIO": GraphErrorEntry(ErrorClass.VALIDATION, VIDEO_PROCESSING_FAILED),
        "FAILED_PROCESSING_VIDEO": GraphErrorEntry(ErrorClass.VALIDATION, VIDEO_PROCESSING_FAILED),
        "INVALID_ASPEC_RATIO": GraphErrorEntry(ErrorClass.VALIDATION, ASPECT_INVALID),
        "INVALID_ASPECT_RATIO": GraphErrorEntry(ErrorClass.VALIDATION, ASPECT_INVALID),
        "INVALID_BIT_RATE": GraphErrorEntry(ErrorClass.VALIDATION, "bit_rate_invalid"),
        "INVALID_DURATION": GraphErrorEntry(ErrorClass.VALIDATION, "duration_invalid"),
        "INVALID_FRAME_RATE": GraphErrorEntry(ErrorClass.VALIDATION, "frame_rate_invalid"),
        "INVALID_AUDIO_CHANNELS": GraphErrorEntry(ErrorClass.VALIDATION, AUDIO_INVALID),
        "INVALID_AUDIO_CHANNEL_LAYOUT": GraphErrorEntry(ErrorClass.VALIDATION, AUDIO_INVALID),
        "UNKNOWN": GraphErrorEntry(ErrorClass.TRANSIENT, CONTAINER_ERROR, definite=True),
        "THREADS_API__LINK_LIMIT_EXCEEDED": GraphErrorEntry(ErrorClass.VALIDATION, "link_limit_exceeded"),
    }

    def authorization_url(self, request: AuthorizationRequest) -> str:
        query = urlencode(
            {
                "client_id": require_client(self.config).client_id,
                "redirect_uri": request.redirect_uri,
                "scope": ",".join(request.scopes),
                "response_type": "code",
                "state": request.state,
            }
        )
        return f"{AUTHORIZE_URL}?{query}"

    def root(self) -> GraphClient:
        return GraphClient(self.http, THREADS_ROOT)

    def api(self, tokens: TokenSet) -> GraphClient:
        return GraphClient(self.http, f"{THREADS_ROOT}/{THREADS_API_VERSION}", tokens.access_token)

    def tokens_from(self, response: TokenResponse, scopes: tuple[str, ...]) -> TokenSet:
        lifetime = timedelta(seconds=response.expires_in) if response.expires_in else DEFAULT_TOKEN_LIFETIME
        return TokenSet(access_token=response.access_token, expires_at=self.clock.now() + lifetime, scopes=scopes)

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        client = require_client(self.config)
        code, redirect_uri = authorization_inputs(request)
        short = await self.root().post(
            "oauth/access_token",
            TokenResponse,
            {
                "client_id": client.client_id,
                "client_secret": client.client_secret.get_secret_value(),
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
        )
        long_lived = await self.root().get(
            "access_token",
            TokenResponse,
            {
                "grant_type": "th_exchange_token",
                "client_secret": client.client_secret.get_secret_value(),
                "access_token": short.access_token.get_secret_value(),
            },
        )
        tokens = self.tokens_from(long_lived, request.scopes)
        profile = await self.api(tokens).get("me", ThreadsProfile, {"fields": PROFILE_FIELDS})
        return ConnectResult((AccountDraft(identity=self.identity_of(profile), tokens=tokens),))

    @staticmethod
    def identity_of(profile: ThreadsProfile) -> AccountIdentity:
        return AccountIdentity(
            external_id=profile.id,
            handle=profile.username,
            display_name=profile.name or profile.username,
            avatar_url=safe_external_url(profile.threads_profile_picture_url),
            provider_user_id=profile.id,
        )

    async def refresh(self, context: AccountContext) -> TokenSet:
        refreshed = await self.root().get(
            "refresh_access_token",
            TokenResponse,
            {"grant_type": "th_refresh_token", "access_token": context.tokens.access_token.get_secret_value()},
        )
        return self.tokens_from(refreshed, context.scopes)

    async def validate(self, context: AccountContext) -> ValidationResult:
        profile = await self.api(context.tokens).get("me", ThreadsProfile, {"fields": PROFILE_FIELDS})
        return ValidationResult(identity=self.identity_of(profile), scopes=context.scopes)

    async def limits(self, context: AccountContext) -> ProviderLimits:
        quota = await self.api(context.tokens).get(
            f"{context.external_account_id}/threads_publishing_limit",
            PublishingQuotaList,
            {"fields": "quota_usage,config"},
        )
        item = quota.data[0] if quota.data else None
        usage = item.quota_usage if item is not None else 0
        total = DEFAULT_QUOTA_TOTAL
        duration = 86_400
        if item is not None and item.config is not None:
            total = item.config.quota_total or total
            duration = item.config.quota_duration or duration
        return ProviderLimits(
            remaining_posts=max(total - usage, 0),
            details={"quotaUsage": usage, "quotaTotal": total, "quotaDurationSeconds": duration},
        )

    async def prepare(self, context: AccountContext, request: PublishRequest) -> UploadHandle:
        created = await self.api(context.tokens).post(
            f"{context.external_account_id}/threads", ObjectId, container_values(request)
        )
        return UploadHandle(state={CONTAINER_ID_KEY: created.id})

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        current = handle
        if needs_new_container(current, CONTAINER_ID_KEY):
            current = await self.prepare(context, request)
            await sink.save(current)
        container_id = state_text(current, CONTAINER_ID_KEY) or ""
        api = self.api(context.tokens)

        async def read() -> ContainerReading:
            return reading_of(await api.get(container_id, ContainerStatus, {"fields": "status,error_message"}))

        return await await_container(read=read, handle=current, sink=sink, pause=self.pause, delays=POLL_DELAYS)

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        del request
        container_id = state_text(handle, CONTAINER_ID_KEY)
        if container_id is None:
            raise ProviderRejectedError("publish_state_missing", "The media container is missing.")
        published = await self.api(context.tokens).post(
            f"{context.external_account_id}/threads_publish", PublishedPost, {"creation_id": container_id}
        )
        state: dict[str, JsonValue] = {CONTAINER_ID_KEY: container_id}
        return PublishResult(
            external_post_id=published.id, external_url=await self.permalink(context, published.id), state=state
        )

    async def permalink(self, context: AccountContext, post_id: str) -> str | None:
        try:
            detail = await self.api(context.tokens).get(post_id, PostDetail, {"fields": "id,permalink"})
        except Exception:
            return None
        return safe_external_url(detail.permalink)

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        if query.external_post_id is not None:
            return StatusResult(
                PostState.PUBLISHED,
                external_post_id=query.external_post_id,
                external_url=await self.permalink(context, query.external_post_id),
            )
        container_id = state_text(query.handle, CONTAINER_ID_KEY) if query.handle is not None else None
        if container_id is None:
            return await self.find_in_window(context, query)
        container = await self.api(context.tokens).get(
            container_id, ContainerStatus, {"fields": "status,error_message"}
        )
        phase = phase_of(container.status)
        if phase is ContainerPhase.PUBLISHED:
            found = await self.find_in_window(context, query)
            if found.state is PostState.PUBLISHED:
                return found
            return StatusResult(PostState.PUBLISHED, detail="media_id_unknown")
        return unpublished_outcome(phase)

    async def find_in_window(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        if not query.caption:
            return StatusResult(PostState.NOT_FOUND, detail="no_caption_to_match")
        api = self.api(context.tokens)
        after: str | None = None
        for _ in range(MAX_LIST_PAGES):
            values = {
                "fields": POST_FIELDS,
                "since": date_of(query.window_start - timedelta(days=1)),
                "until": date_of(query.window_end + timedelta(days=1)),
                "limit": LIST_PAGE_SIZE,
            }
            if after is not None:
                values["after"] = after
            posts = await api.get(f"{context.external_account_id}/threads", PostList, values)
            for post in posts.data:
                posted = parse_graph_time(post.timestamp)
                if in_window(posted, query.window_start, query.window_end) and caption_matches(
                    query.caption, post.text
                ):
                    return StatusResult(
                        PostState.PUBLISHED, external_post_id=post.id, external_url=safe_external_url(post.permalink)
                    )
            after = posts.paging.next_cursor() if posts.paging is not None else None
            if after is None:
                break
        return StatusResult(PostState.NOT_FOUND)
