from typing import Final

from pydantic import Field, SecretStr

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
from motionile.modules.publishing.providers.errors import ProviderRejectedError
from motionile.modules.publishing.providers.external_urls import safe_external_url
from motionile.modules.publishing.providers.graph import (
    CONTAINER_ERROR,
    LIST_PAGE_SIZE,
    MAX_LIST_PAGES,
    ContainerPhase,
    ContainerReading,
    GraphClient,
    GraphModel,
    GraphProvider,
    ObjectId,
    Paging,
    PublishingQuotaList,
    await_container,
    caption_matches,
    compose_text,
    in_window,
    needs_new_container,
    parse_graph_time,
    phase_of,
    signed_pull_url,
    state_text,
    subcode_in,
    unix,
    unpublished_outcome,
)
from motionile.modules.publishing.providers.meta_login import (
    PAGE_FIELDS_WITH_INSTAGRAM,
    FacebookLogin,
    InstagramAccount,
    PageEntry,
    facebook_authorization_url,
    facebook_login,
    graph_base,
    list_pages,
)
from motionile.modules.publishing.providers.registry import provider_registry

INSTAGRAM_HOSTS: Final = ("graph.facebook.com",)
CREATE_POLL_DELAYS: Final = (10.0, 20.0, 30.0, 60.0, 60.0, 60.0, 60.0)
CONTAINER_ID_KEY: Final = "containerId"
CONFIG_ISSUE_KEY: Final = "configIssue"
ACCOUNT_TYPE: Final = "professional"
DEFAULT_QUOTA_TOTAL: Final = 50
JPEG: Final = "image/jpeg"
MEDIA_FIELDS: Final = "id,caption,permalink,timestamp,media_type,media_product_type"
PROFILE_FIELDS: Final = "id,username,name,profile_picture_url"
PROFESSIONAL_REQUIRED: Final = (
    "Motionile publishes to Instagram professional accounts (Business or Creator) that are linked to a Facebook Page "
    "you manage. Switch your Instagram account to a professional account, link it to a Page, then connect again."
)


class ContainerStatus(GraphModel):
    status_code: str | None = None
    status: str | None = None


class PublishedMedia(GraphModel):
    id: str
    config_issue: str | None = None


class MediaDetail(GraphModel):
    id: str | None = None
    permalink: str | None = None
    timestamp: str | None = None


class MediaItem(GraphModel):
    id: str
    caption: str | None = None
    permalink: str | None = None
    timestamp: str | None = None
    media_type: str | None = None
    media_product_type: str | None = None


class MediaList(GraphModel):
    data: list[MediaItem] = Field(default_factory=list[MediaItem])
    paging: Paging | None = None


def reading_of(container: ContainerStatus) -> ContainerReading:
    phase = phase_of(container.status_code)
    return ContainerReading(phase, container.status, subcode_in(container.status) or CONTAINER_ERROR)


def identity_of(profile: InstagramAccount, page_id: str | None, user_id: str | None) -> AccountIdentity:
    metadata: dict[str, JsonValue] = {"pageId": page_id} if page_id else {}
    return AccountIdentity(
        external_id=profile.id,
        handle=profile.username,
        display_name=profile.name or profile.username,
        avatar_url=safe_external_url(profile.profile_picture_url),
        account_type=ACCOUNT_TYPE,
        metadata=metadata,
        provider_user_id=user_id,
    )


def container_values(request: PublishRequest) -> dict[str, str]:
    values = {"media_type": "REELS", "video_url": signed_pull_url(request, "Instagram")}
    caption = compose_text(request.caption, request.hashtags)
    if caption:
        values["caption"] = caption
    share = request.settings.get("share_to_feed")
    if isinstance(share, bool):
        values["share_to_feed"] = "true" if share else "false"
    thumbnail = request.thumbnail
    offset = request.settings.get("thumb_offset_ms")
    if thumbnail is not None and thumbnail.signed_url and thumbnail.content_type == JPEG:
        values["cover_url"] = thumbnail.signed_url
    elif isinstance(offset, int) and not isinstance(offset, bool) and offset >= 0:
        values["thumb_offset"] = str(offset)
    if request.settings.get("is_ai_generated") is True:
        values["is_ai_generated"] = "true"
    return values


@provider_registry.register
class InstagramProvider(GraphProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.INSTAGRAM,
        kind=ConnectionKind.OAUTH,
        allowed_hosts=INSTAGRAM_HOSTS,
        selects_account=True,
    )

    def authorization_url(self, request: AuthorizationRequest) -> str:
        return facebook_authorization_url(self.config, request)

    def graph(self, tokens: TokenSet) -> GraphClient:
        return GraphClient(self.http, graph_base(self.config), tokens.access_token)

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        login = await facebook_login(self.http, self.config, request)
        pages = await list_pages(self.http, self.config, login, fields=PAGE_FIELDS_WITH_INSTAGRAM)
        drafts: dict[str, AccountDraft] = {}
        for page in pages:
            if page.access_token is not None and page.instagram_business_account is not None:
                draft = self.draft_of(page, page.instagram_business_account, page.access_token, login)
                drafts.setdefault(draft.identity.external_id, draft)
        if not drafts:
            raise ProviderRejectedError("instagram_professional_required", PROFESSIONAL_REQUIRED)
        return ConnectResult(tuple(drafts.values()))

    @staticmethod
    def draft_of(page: PageEntry, account: InstagramAccount, token: SecretStr, login: FacebookLogin) -> AccountDraft:
        return AccountDraft(
            identity=identity_of(account, page.id, login.user_id),
            tokens=TokenSet(access_token=token, scopes=login.granted),
        )

    async def refresh(self, context: AccountContext) -> TokenSet:
        await self.validate(context)
        return context.tokens

    async def validate(self, context: AccountContext) -> ValidationResult:
        profile = await self.graph(context.tokens).get(
            context.external_account_id, InstagramAccount, {"fields": PROFILE_FIELDS}
        )
        return ValidationResult(identity=identity_of(profile, None, None), scopes=context.scopes)

    async def limits(self, context: AccountContext) -> ProviderLimits:
        quota = await self.graph(context.tokens).get(
            f"{context.external_account_id}/content_publishing_limit",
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
        created = await self.graph(context.tokens).post(
            f"{context.external_account_id}/media", ObjectId, container_values(request)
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
        graph = self.graph(context.tokens)

        async def read() -> ContainerReading:
            return reading_of(await graph.get(container_id, ContainerStatus, {"fields": "status_code,status"}))

        return await await_container(read=read, handle=current, sink=sink, pause=self.pause, delays=CREATE_POLL_DELAYS)

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        del request
        container_id = state_text(handle, CONTAINER_ID_KEY)
        if container_id is None:
            raise ProviderRejectedError("publish_state_missing", "The media container is missing.")
        published = await self.graph(context.tokens).post(
            f"{context.external_account_id}/media_publish", PublishedMedia, {"creation_id": container_id}
        )
        state: dict[str, JsonValue] = {CONTAINER_ID_KEY: container_id}
        if published.config_issue:
            state[CONFIG_ISSUE_KEY] = published.config_issue
        return PublishResult(
            external_post_id=published.id, external_url=await self.permalink(context, published.id), state=state
        )

    async def permalink(self, context: AccountContext, media_id: str) -> str | None:
        try:
            detail = await self.graph(context.tokens).get(media_id, MediaDetail, {"fields": "permalink,shortcode"})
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
        return await self.status_of_container(context, query, container_id)

    async def status_of_container(self, context: AccountContext, query: StatusQuery, container_id: str) -> StatusResult:
        container = await self.graph(context.tokens).get(
            container_id, ContainerStatus, {"fields": "status_code,status"}
        )
        phase = phase_of(container.status_code)
        if phase is ContainerPhase.PUBLISHED:
            found = await self.find_in_window(context, query)
            return (
                found
                if found.state is PostState.PUBLISHED
                else StatusResult(PostState.PUBLISHED, detail="media_id_unknown")
            )
        return unpublished_outcome(phase)

    async def find_in_window(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        if not query.caption:
            return StatusResult(PostState.NOT_FOUND, detail="no_caption_to_match")
        graph = self.graph(context.tokens)
        after: str | None = None
        for _ in range(MAX_LIST_PAGES):
            values = {
                "fields": MEDIA_FIELDS,
                "since": unix(query.window_start),
                "until": unix(query.window_end),
                "limit": LIST_PAGE_SIZE,
            }
            if after is not None:
                values["after"] = after
            media = await graph.get(f"{context.external_account_id}/media", MediaList, values)
            for item in media.data:
                posted = parse_graph_time(item.timestamp)
                if in_window(posted, query.window_start, query.window_end) and caption_matches(
                    query.caption, item.caption
                ):
                    return StatusResult(
                        PostState.PUBLISHED, external_post_id=item.id, external_url=safe_external_url(item.permalink)
                    )
            after = media.paging.next_cursor() if media.paging is not None else None
            if after is None:
                break
        return StatusResult(PostState.NOT_FOUND)
