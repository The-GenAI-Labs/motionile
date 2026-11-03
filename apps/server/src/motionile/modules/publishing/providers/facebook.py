from collections.abc import Mapping
from typing import ClassVar, Final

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
    PublishRequest,
    PublishResult,
    StatusQuery,
    StatusResult,
    TokenSet,
    UploadHandle,
    ValidationResult,
)
from motionile.modules.publishing.providers.errors import ErrorClass, ProviderCallError, ProviderRejectedError
from motionile.modules.publishing.providers.external_urls import safe_external_url
from motionile.modules.publishing.providers.graph import (
    LIST_PAGE_SIZE,
    MAX_LIST_PAGES,
    ContainerPhase,
    ContainerReading,
    GraphClient,
    GraphErrorEntry,
    GraphModel,
    GraphProvider,
    Paging,
    await_container,
    caption_matches,
    compose_text,
    in_window,
    needs_new_container,
    parse_graph_time,
    read_model,
    state_text,
    unix,
    with_state,
)
from motionile.modules.publishing.providers.meta_login import (
    PAGE_FIELDS,
    FacebookLogin,
    PageEntry,
    facebook_authorization_url,
    facebook_login,
    graph_base,
    list_pages,
)
from motionile.modules.publishing.providers.registry import provider_registry

FACEBOOK_HOSTS: Final = ("graph.facebook.com", "rupload.facebook.com")
UPLOAD_ORIGIN: Final = "https://rupload.facebook.com/video-upload"
WEB_ORIGIN: Final = "https://www.facebook.com"
UPLOAD_POLL_DELAYS: Final = (5.0, 10.0, 15.0, 30.0, 30.0, 60.0, 60.0, 60.0, 30.0)
VIDEO_ID_KEY: Final = "videoId"
UPLOAD_URL_KEY: Final = "uploadUrl"
FILE_SENT_KEY: Final = "fileSent"
FINISH_PHASE: Final = "finish"
PUBLISHED_STATE: Final = "PUBLISHED"
ACCOUNT_TYPE: Final = "page"
FAILED_UPLOAD: Final = "video_upload_failed"
FAILED_PROCESSING: Final = "video_processing_failed"
PUBLISH_REJECTED: Final = "publish_rejected"
UPLOAD_FAILED_VIDEO_STATES: Final = frozenset({"error", "upload_failed"})
UPLOAD_DONE_VIDEO_STATES: Final = frozenset({"upload_complete", "processing", "ready"})
FAILED_VIDEO_STATES: Final = frozenset({"error", "upload_failed", "expired"})


class StartResponse(GraphModel):
    video_id: str
    upload_url: str | None = None


class SuccessResponse(GraphModel):
    success: bool = False


class Phase(GraphModel):
    status: str | None = None
    publish_status: str | None = None


class VideoStatus(GraphModel):
    video_status: str | None = None
    uploading_phase: Phase | None = None
    processing_phase: Phase | None = None
    publishing_phase: Phase | None = None


class VideoStatusResponse(GraphModel):
    status: VideoStatus | None = None


class PermalinkResponse(GraphModel):
    permalink_url: str | None = None


class PageProfile(GraphModel):
    id: str
    name: str | None = None


class ReelItem(GraphModel):
    id: str
    description: str | None = None
    updated_time: str | None = None


class ReelList(GraphModel):
    data: list[ReelItem] = Field(default_factory=list[ReelItem])
    paging: Paging | None = None


def reading_of(response: VideoStatusResponse) -> ContainerReading:
    status = response.status
    if status is None:
        return ContainerReading(ContainerPhase.IN_PROGRESS)
    video_state = (status.video_status or "").lower()
    uploading = (status.uploading_phase.status if status.uploading_phase is not None else None) or ""
    if video_state in UPLOAD_FAILED_VIDEO_STATES or uploading.lower() == "error":
        return ContainerReading(ContainerPhase.ERROR, "The platform could not fetch the video.", FAILED_UPLOAD)
    if video_state == "expired":
        return ContainerReading(ContainerPhase.EXPIRED)
    if uploading.lower() == "complete" or video_state in UPLOAD_DONE_VIDEO_STATES:
        return ContainerReading(ContainerPhase.FINISHED)
    return ContainerReading(ContainerPhase.IN_PROGRESS)


def status_of(response: VideoStatusResponse) -> PostState:
    status = response.status
    if status is None:
        return PostState.NOT_FOUND
    publishing = (status.publishing_phase.publish_status if status.publishing_phase is not None else None) or ""
    video_state = (status.video_status or "").lower()
    if publishing.lower() == "published":
        return PostState.PUBLISHED
    if publishing.lower() == "error" or video_state in FAILED_VIDEO_STATES:
        return PostState.FAILED
    if video_state in {"uploading", "processing", "upload_complete"}:
        return PostState.PROCESSING
    return PostState.NOT_FOUND


def public_url(video_id: str) -> str:
    return f"{WEB_ORIGIN}/video.php?v={video_id}"


def absolute_url(value: str) -> str:
    return value if value.startswith("https://") else f"{WEB_ORIGIN}{value}"


@provider_registry.register
class FacebookProvider(GraphProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.FACEBOOK,
        kind=ConnectionKind.OAUTH,
        allowed_hosts=FACEBOOK_HOSTS,
        selects_account=True,
    )
    error_names: ClassVar[Mapping[str, GraphErrorEntry]] = {
        FAILED_UPLOAD: GraphErrorEntry(ErrorClass.TRANSIENT, "media_fetch_failed", definite=True),
        FAILED_PROCESSING: GraphErrorEntry(ErrorClass.VALIDATION, FAILED_PROCESSING),
        PUBLISH_REJECTED: GraphErrorEntry(ErrorClass.REJECTED, PUBLISH_REJECTED),
    }

    def authorization_url(self, request: AuthorizationRequest) -> str:
        return facebook_authorization_url(self.config, request)

    def graph(self, tokens: TokenSet) -> GraphClient:
        return GraphClient(self.http, graph_base(self.config), tokens.access_token)

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        login = await facebook_login(self.http, self.config, request)
        pages = await list_pages(self.http, self.config, login, fields=PAGE_FIELDS)
        drafts = tuple(
            self.draft_of(page, page.access_token, login)
            for page in pages
            if page.access_token is not None and page.can_create_content()
        )
        if not drafts:
            raise ProviderRejectedError(
                "facebook_page_required",
                "Motionile publishes to Facebook Pages. Make sure you can create content on at least one Page, "
                "then connect again and select it.",
            )
        return ConnectResult(drafts)

    @staticmethod
    def draft_of(page: PageEntry, token: SecretStr, login: FacebookLogin) -> AccountDraft:
        metadata: dict[str, JsonValue] = {"category": page.category} if page.category else {}
        return AccountDraft(
            identity=AccountIdentity(
                external_id=page.id,
                display_name=page.name,
                avatar_url=safe_external_url(page.picture_url()),
                account_type=ACCOUNT_TYPE,
                metadata=metadata,
                provider_user_id=login.user_id,
            ),
            tokens=TokenSet(access_token=token, scopes=login.granted),
        )

    async def refresh(self, context: AccountContext) -> TokenSet:
        await self.validate(context)
        return context.tokens

    async def validate(self, context: AccountContext) -> ValidationResult:
        page = await self.graph(context.tokens).get(context.external_account_id, PageProfile, {"fields": "id,name"})
        return ValidationResult(
            identity=AccountIdentity(external_id=page.id, display_name=page.name, account_type=ACCOUNT_TYPE),
            scopes=context.scopes,
        )

    async def prepare(self, context: AccountContext, request: PublishRequest) -> UploadHandle:
        del request
        started = await self.graph(context.tokens).post(
            f"{context.external_account_id}/video_reels", StartResponse, {"upload_phase": "start"}
        )
        return UploadHandle(state={VIDEO_ID_KEY: started.video_id, UPLOAD_URL_KEY: started.upload_url or ""})

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        current = handle
        if needs_new_container(current, VIDEO_ID_KEY):
            current = await self.prepare(context, request)
            await sink.save(current)
        video_id = state_text(current, VIDEO_ID_KEY) or ""
        if current.state.get(FILE_SENT_KEY) is not True:
            await self.send_file(context, current, request)
            current = with_state(current, **{FILE_SENT_KEY: True})
            await sink.save(current)
        graph = self.graph(context.tokens)

        async def read() -> ContainerReading:
            return reading_of(await graph.get(video_id, VideoStatusResponse, {"fields": "status"}))

        return await await_container(read=read, handle=current, sink=sink, pause=self.pause, delays=UPLOAD_POLL_DELAYS)

    async def send_file(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> None:
        if request.video is None or not request.video.signed_url:
            raise ProviderRejectedError("signed_url_required", "Facebook pulls the video from a signed address.")
        video_id = state_text(handle, VIDEO_ID_KEY) or ""
        url = state_text(handle, UPLOAD_URL_KEY) or f"{UPLOAD_ORIGIN}/{video_id}"
        response = await self.http.request(
            "POST",
            url,
            headers={
                "Authorization": f"OAuth {context.tokens.access_token.get_secret_value()}",
                "file_url": request.video.signed_url,
            },
        )
        if not read_model(response, SuccessResponse).success:
            raise ProviderCallError("Facebook did not accept the video address.", platform_code=FAILED_UPLOAD)

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        video_id = state_text(handle, VIDEO_ID_KEY)
        if video_id is None:
            raise ProviderRejectedError("publish_state_missing", "The upload session is missing.")
        values = {
            "video_id": video_id,
            "upload_phase": FINISH_PHASE,
            "video_state": PUBLISHED_STATE,
            "description": compose_text(request.caption, request.hashtags),
        }
        if request.title:
            values["title"] = request.title
        if request.settings.get("is_ai_generated") is True:
            values["is_ai_generated"] = "true"
        finished = await self.graph(context.tokens).post(
            f"{context.external_account_id}/video_reels", SuccessResponse, values
        )
        if not finished.success:
            raise ProviderCallError("Facebook did not publish the reel.", platform_code=PUBLISH_REJECTED)
        return PublishResult(
            external_post_id=video_id,
            external_url=await self.permalink(context, video_id),
            state={VIDEO_ID_KEY: video_id},
        )

    async def permalink(self, context: AccountContext, video_id: str) -> str:
        try:
            found = await self.graph(context.tokens).get(video_id, PermalinkResponse, {"fields": "permalink_url"})
        except Exception:
            return public_url(video_id)
        return (safe_external_url(absolute_url(found.permalink_url)) if found.permalink_url else None) or public_url(
            video_id
        )

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        video_id = state_text(query.handle, VIDEO_ID_KEY) if query.handle is not None else None
        video_id = video_id or query.external_post_id
        if video_id is not None:
            response = await self.graph(context.tokens).get(video_id, VideoStatusResponse, {"fields": "status"})
            state = status_of(response)
            if state is not PostState.NOT_FOUND:
                url = public_url(video_id) if state is PostState.PUBLISHED else None
                return StatusResult(state, external_post_id=video_id, external_url=url)
        return await self.find_in_window(context, query)

    async def find_in_window(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        if not query.caption:
            return StatusResult(PostState.NOT_FOUND, detail="no_caption_to_match")
        graph = self.graph(context.tokens)
        after: str | None = None
        for _ in range(MAX_LIST_PAGES):
            values = {
                "fields": "id,description,updated_time",
                "since": unix(query.window_start),
                "until": unix(query.window_end),
                "limit": LIST_PAGE_SIZE,
            }
            if after is not None:
                values["after"] = after
            reels = await graph.get(f"{context.external_account_id}/video_reels", ReelList, values)
            for reel in reels.data:
                updated = parse_graph_time(reel.updated_time)
                if in_window(updated, query.window_start, query.window_end) and caption_matches(
                    query.caption, reel.description
                ):
                    return StatusResult(PostState.PUBLISHED, external_post_id=reel.id, external_url=public_url(reel.id))
            after = reels.paging.next_cursor() if reels.paging is not None else None
            if after is None:
                break
        return StatusResult(PostState.NOT_FOUND)
