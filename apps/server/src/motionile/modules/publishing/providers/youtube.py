import secrets
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final
from urllib.parse import quote, urlencode, urlsplit

import orjson
from pydantic import Field

from motionile.core.clock import Clock, SystemClock
from motionile.core.http.safe_client import SafeResponse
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
    MediaSource,
    MediaStream,
    OAuthPublisherProvider,
    PostState,
    ProviderConfig,
    ProviderDescriptor,
    ProviderHttp,
    ProviderLimits,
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
    ProviderCallError,
    ProviderRejectedError,
    Stage,
    safe_detail,
)
from motionile.modules.publishing.providers.external_urls import safe_external_url
from motionile.modules.publishing.providers.google import (
    GOOGLE_API_HOST,
    OAUTH_HOSTS,
    GoogleModel,
    authorization_url,
    bearer,
    error_from_response,
    exchange_code,
    invalid_request,
    parse_model,
    refresh_tokens,
    revoke_token,
    verify_scopes,
    wait_until_quota_reset,
    with_retry_after,
)
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets
from motionile.modules.publishing.providers.registry import provider_registry

API_BASE: Final = "https://www.googleapis.com/youtube/v3"
UPLOAD_BASE: Final = "https://www.googleapis.com/upload/youtube/v3"
UPLOAD_SESSION_PATH: Final = "/upload/youtube/v3/"
WATCH_URL: Final = "https://www.youtube.com/watch?v="
SCOPE_FORCE_SSL: Final = "https://www.googleapis.com/auth/youtube.force-ssl"
CHUNK_UNIT: Final = 256 * 1024
CHUNK_SIZE: Final = 32 * CHUNK_UNIT
MAX_TITLE_CHARS: Final = 100
MAX_DESCRIPTION_BYTES: Final = 5000
MAX_TAG_CHARS: Final = 500
MAX_HASHTAGS: Final = 60
MAX_THUMBNAIL_BYTES: Final = 50 * 1024 * 1024
MAX_CAPTION_BYTES: Final = 100 * 1024 * 1024
MAX_PAGE_ITEMS: Final = 50
SHORTS_MAX_DURATION_MS: Final = 180_000
MATCH_SLACK: Final = timedelta(minutes=10)
PRIVACY_VALUES: Final = ("private", "unlisted", "public")
THUMBNAIL_TYPES: Final = frozenset({"image/jpeg", "image/png", "application/octet-stream"})
HTTP_OK: Final = 200
HTTP_CREATED: Final = 201
HTTP_RESUME_INCOMPLETE: Final = 308
HTTP_NOT_FOUND: Final = 404
HTTP_GONE: Final = 410
HTTP_FORBIDDEN: Final = 403
HTTP_CONFLICT: Final = 409
SESSION_EXPIRED: Final = "uploadSessionExpired"

DAILY_QUOTA_CODES: Final = frozenset({"quota_exceeded", "upload_limit_exceeded"})

YOUTUBE_ERROR_RULES: Final[tuple[ErrorRule, ...]] = (
    ErrorRule(ErrorClass.AUTH, "token_revoked", platform_codes=frozenset({"invalid_grant"})),
    ErrorRule(ErrorClass.TRANSIENT, "upload_session_expired", platform_codes=frozenset({SESSION_EXPIRED})),
    ErrorRule(ErrorClass.RATE_LIMITED, "upload_limit_exceeded", platform_codes=frozenset({"uploadLimitExceeded"})),
    ErrorRule(
        ErrorClass.RATE_LIMITED,
        "quota_exceeded",
        platform_codes=frozenset(
            {
                "quotaExceeded",
                "dailyLimitExceeded",
                "limitExceeded",
                "servingLimitExceeded",
                "variableTermLimitExceeded",
            }
        ),
    ),
    ErrorRule(
        ErrorClass.RATE_LIMITED,
        "rate_limit_exceeded",
        platform_codes=frozenset(
            {"rateLimitExceeded", "userRateLimitExceeded", "concurrentLimitExceeded", "uploadRateLimitExceeded"}
        ),
    ),
    ErrorRule(ErrorClass.AUTH, "unauthorized", platform_codes=frozenset({"authError", "unauthorized", "expired"})),
    ErrorRule(
        ErrorClass.AUTH,
        "permission_denied",
        status_codes=frozenset({403}),
        platform_codes=frozenset(
            {
                "forbidden",
                "insufficientPermissions",
                "insufficientAuthorizedParty",
                "insufficientAudience",
                "accessNotConfigured",
                "accountDeleted",
                "accountDisabled",
                "accountUnverified",
            }
        ),
    ),
    ErrorRule(
        ErrorClass.REJECTED,
        "privacy_not_allowed",
        platform_codes=frozenset({"forbiddenPrivacySetting", "forbiddenLicenseSetting"}),
    ),
    ErrorRule(
        ErrorClass.VALIDATION,
        "invalid_request",
        status_codes=frozenset({400}),
        platform_codes=frozenset(
            {
                "invalidTitle",
                "invalidDescription",
                "invalidTags",
                "invalidCategoryId",
                "invalidPublishAt",
                "invalidVideoMetadata",
                "invalidRecordingDetails",
                "invalidFilename",
                "defaultLanguageNotSet",
                "mediaBodyRequired",
                "invalidImage",
                "invalidMetadata",
                "contentRequired",
                "nameTooLong",
                "invalidParameter",
                "badRequest",
                "required",
                "parseError",
                "invalid",
            }
        ),
    ),
    ErrorRule(
        ErrorClass.VALIDATION,
        "conflict",
        platform_codes=frozenset({"captionExists", "conflict", "duplicate"}),
    ),
    ErrorRule(ErrorClass.VALIDATION, "not_found", platform_codes=frozenset({"videoNotFound", "notFound"})),
    ErrorRule(
        ErrorClass.VALIDATION,
        "request_too_large",
        platform_codes=frozenset({"uploadTooLarge", "backendRequestTooLarge"}),
    ),
    ErrorRule(ErrorClass.VALIDATION, "not_implemented", status_codes=frozenset({501})),
    ErrorRule(ErrorClass.VALIDATION, "conflict", status_codes=frozenset({409})),
    ErrorRule(ErrorClass.VALIDATION, "not_found", status_codes=frozenset({404})),
)


class Thumbnail(GoogleModel):
    url: str


class Thumbnails(GoogleModel):
    default: Thumbnail | None = None


class ChannelSnippet(GoogleModel):
    title: str | None = None
    custom_url: str | None = None
    thumbnails: Thumbnails | None = None


class RelatedPlaylists(GoogleModel):
    uploads: str | None = None


class ChannelContentDetails(GoogleModel):
    related_playlists: RelatedPlaylists | None = None


class ChannelStatus(GoogleModel):
    long_uploads_status: str | None = None


class Channel(GoogleModel):
    id: str
    snippet: ChannelSnippet | None = None
    content_details: ChannelContentDetails | None = None
    status: ChannelStatus | None = None


class ChannelList(GoogleModel):
    items: list[Channel] = Field(default_factory=list[Channel])


class VideoSnippet(GoogleModel):
    title: str | None = None
    description: str | None = None
    published_at: datetime | None = None


class VideoStatus(GoogleModel):
    upload_status: str | None = None
    privacy_status: str | None = None
    failure_reason: str | None = None
    rejection_reason: str | None = None


class ProcessingDetails(GoogleModel):
    processing_status: str | None = None


class Video(GoogleModel):
    id: str
    snippet: VideoSnippet | None = None
    status: VideoStatus | None = None
    processing_details: ProcessingDetails | None = None


class VideoList(GoogleModel):
    items: list[Video] = Field(default_factory=list[Video])


class PlaylistResource(GoogleModel):
    video_id: str | None = None


class PlaylistSnippet(GoogleModel):
    resource_id: PlaylistResource | None = None


class PlaylistItem(GoogleModel):
    snippet: PlaylistSnippet | None = None


class PlaylistItemList(GoogleModel):
    items: list[PlaylistItem] = Field(default_factory=list[PlaylistItem])


@dataclass(frozen=True, slots=True)
class VideoSettings:
    privacy_status: str
    made_for_kids: bool
    category_id: str
    tags: tuple[str, ...]
    contains_synthetic_media: bool | None
    caption_language: str


@dataclass(frozen=True, slots=True)
class UploadProgress:
    received: int
    video: Video | None = None


def text_setting(settings: Mapping[str, JsonValue], key: str) -> str | None:
    value = settings.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def tag_settings(settings: Mapping[str, JsonValue]) -> tuple[str, ...]:
    value = settings.get("tags")
    if value is None:
        return ()
    if not isinstance(value, list):
        raise invalid_request("invalidTags", "Tags must be a list of strings.")
    tags: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise invalid_request("invalidTags", "Tags must be non-empty strings.")
        tags.append(item.strip())
    if tags_length(tags) > MAX_TAG_CHARS:
        raise invalid_request("invalidTags", "The tags are longer than the platform allows.")
    return tuple(tags)


def tags_length(tags: list[str] | tuple[str, ...]) -> int:
    total = sum(len(tag) + (2 if " " in tag else 0) for tag in tags)
    return total + max(len(tags) - 1, 0)


def video_settings(settings: Mapping[str, JsonValue]) -> VideoSettings:
    privacy = text_setting(settings, "privacy_status")
    if privacy not in PRIVACY_VALUES:
        raise invalid_request("invalidVideoMetadata", "The privacy status must be private, unlisted or public.")
    kids = settings.get("made_for_kids")
    if not isinstance(kids, bool):
        raise invalid_request("required", "The made-for-kids declaration is required.")
    category = text_setting(settings, "category_id")
    if category is None or not category.isdigit():
        raise invalid_request("invalidCategoryId", "A numeric video category is required.")
    synthetic = settings.get("contains_synthetic_media")
    return VideoSettings(
        privacy_status=privacy,
        made_for_kids=kids,
        category_id=category,
        tags=tag_settings(settings),
        contains_synthetic_media=synthetic if isinstance(synthetic, bool) else None,
        caption_language=text_setting(settings, "caption_language") or "en",
    )


def hashtag_text(hashtags: tuple[str, ...]) -> str:
    cleaned = [tag.strip().lstrip("#").strip() for tag in hashtags]
    return " ".join(f"#{tag}" for tag in cleaned if tag)


def compose_description(caption: str | None, hashtags: tuple[str, ...]) -> str:
    parts = [part for part in ((caption or "").strip(), hashtag_text(hashtags)) if part]
    return "\n\n".join(parts)


def checked_title(title: str | None) -> str:
    cleaned = (title or "").strip()
    if not cleaned or len(cleaned) > MAX_TITLE_CHARS or "<" in cleaned or ">" in cleaned:
        raise invalid_request("invalidTitle", "The title must be 1 to 100 characters without angle brackets.")
    return cleaned


def checked_description(description: str, hashtags: tuple[str, ...]) -> str:
    if len(description.encode()) > MAX_DESCRIPTION_BYTES or "<" in description or ">" in description:
        raise invalid_request(
            "invalidDescription", "The description must stay within 5000 bytes without angle brackets."
        )
    if len(hashtags) > MAX_HASHTAGS:
        raise invalid_request("invalidDescription", "Too many hashtags.")
    return description


def is_short(video: MediaSource | None) -> bool:
    if video is None or video.duration_ms is None or video.width is None or video.height is None:
        return False
    return video.duration_ms <= SHORTS_MAX_DURATION_MS and video.height >= video.width


def require_video(request: PublishRequest) -> MediaSource:
    video = request.video
    if video is None or video.size_bytes <= 0 or video.stream is None:
        raise invalid_request("mediaBodyRequired", "A video to upload is required.")
    if not (video.content_type.startswith("video/") or video.content_type == "application/octet-stream"):
        raise invalid_request("invalidVideoMetadata", "The media type is not a video type.")
    return video


def watch_url(video_id: str) -> str:
    return f"{WATCH_URL}{quote(video_id, safe='')}"


def avatar_of(channel: Channel) -> str | None:
    thumbnails = channel.snippet.thumbnails if channel.snippet else None
    url = thumbnails.default.url if thumbnails and thumbnails.default else None
    return safe_external_url(url)


def identity_of(channel: Channel) -> AccountIdentity:
    snippet = channel.snippet
    related = channel.content_details.related_playlists if channel.content_details else None
    metadata: dict[str, JsonValue] = {}
    if related is not None and related.uploads:
        metadata["uploadsPlaylistId"] = related.uploads
    if channel.status is not None and channel.status.long_uploads_status:
        metadata["longUploadsStatus"] = channel.status.long_uploads_status
    return AccountIdentity(
        external_id=channel.id,
        handle=snippet.custom_url if snippet else None,
        display_name=snippet.title if snippet else None,
        avatar_url=avatar_of(channel),
        account_type="channel",
        metadata=metadata,
    )


async def read_chunks(source: MediaStream, offset: int) -> AsyncGenerator[tuple[int, bytes]]:
    buffer = bytearray()
    position = offset
    async for part in source.open(offset):
        buffer.extend(part)
        while len(buffer) >= CHUNK_SIZE:
            yield position, bytes(buffer[:CHUNK_SIZE])
            del buffer[:CHUNK_SIZE]
            position += CHUNK_SIZE
    if buffer:
        yield position, bytes(buffer)


def read_progress(response: SafeResponse, total: int) -> UploadProgress:
    status = response.status_code
    if status in {HTTP_OK, HTTP_CREATED}:
        return UploadProgress(total, parse_model(response, Video))
    if status == HTTP_RESUME_INCOMPLETE:
        return UploadProgress(received_bytes(response))
    if status in {HTTP_NOT_FOUND, HTTP_GONE}:
        raise ProviderCallError(
            "The upload session is no longer available.", status_code=HTTP_NOT_FOUND, platform_code=SESSION_EXPIRED
        )
    raise error_from_response(response)


def received_bytes(response: SafeResponse) -> int:
    header = response.headers.get("range")
    if header is None:
        return 0
    prefix = "bytes=0-"
    last = header[len(prefix) :] if header.startswith(prefix) else ""
    if not last.isdigit():
        raise ProviderCallError("The platform reported an unreadable upload position.")
    return int(last) + 1


def session_uri_of(response: SafeResponse) -> str:
    location: str | None = response.headers.get("location")
    if location is None:
        raise ProviderCallError("The platform returned no upload location.")
    parts = urlsplit(location)
    if (
        parts.scheme != "https"
        or (parts.hostname or "").lower() != GOOGLE_API_HOST
        or parts.username is not None
        or parts.password is not None
        or not parts.path.startswith(UPLOAD_SESSION_PATH)
    ):
        raise ProviderCallError("The platform returned an unusable upload location.")
    return location


def state_text(state: Mapping[str, JsonValue], key: str) -> str | None:
    value = state.get(key)
    return value if isinstance(value, str) and value else None


@provider_registry.register
class YouTubeProvider(OAuthPublisherProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.YOUTUBE,
        kind=ConnectionKind.OAUTH,
        allowed_hosts=(*OAUTH_HOSTS, GOOGLE_API_HOST),
        uses_pkce=True,
        selects_account=True,
        revocable=True,
    )
    error_rules = YOUTUBE_ERROR_RULES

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
            missing_code="youtube_scopes_missing",
            unexpected_code="youtube_scopes_unexpected",
        )
        if tokens.refresh_token is None:
            raise ProviderRejectedError(
                "youtube_refresh_token_missing", "YouTube did not allow Motionile to stay connected."
            )
        channels = await self._channels(tokens)
        if not channels:
            raise ProviderRejectedError("youtube_channel_required", "This Google account has no YouTube channel.")
        return ConnectResult(tuple(AccountDraft(identity_of(channel), tokens) for channel in channels))

    async def refresh(self, context: AccountContext) -> TokenSet:
        return await refresh_tokens(self.http, self.config, context.tokens, self.clock)

    async def validate(self, context: AccountContext) -> ValidationResult:
        channels = await self._channels(context.tokens)
        channel = next((item for item in channels if item.id == context.external_account_id), None)
        if channel is None:
            raise ProviderRejectedError("youtube_channel_missing", "The connected YouTube channel is not reachable.")
        return ValidationResult(identity=identity_of(channel), scopes=context.scopes)

    async def revoke(self, context: AccountContext) -> None:
        try:
            await revoke_token(self.http, context.tokens)
        except ProviderCallError as error:
            if error.platform_code != "invalid_token":
                raise

    async def limits(self, context: AccountContext) -> ProviderLimits:
        del context
        options = PRIVACY_VALUES if self.config.audited else ("private",)
        return ProviderLimits(
            privacy_options=options,
            details={
                "audited": self.config.audited,
                "declaredPrivacyOptions": list(PRIVACY_VALUES),
                "shortsMaxDurationMs": SHORTS_MAX_DURATION_MS,
                "titleMaxChars": MAX_TITLE_CHARS,
                "descriptionMaxBytes": MAX_DESCRIPTION_BYTES,
            },
        )

    async def prepare(self, context: AccountContext, request: PublishRequest) -> UploadHandle:
        video = require_video(request)
        settings = video_settings(request.settings)
        title = checked_title(request.title)
        description = checked_description(compose_description(request.caption, request.hashtags), request.hashtags)
        privacy = settings.privacy_status if self.config.audited else "private"
        snippet: dict[str, JsonValue] = {"title": title, "description": description, "categoryId": settings.category_id}
        if settings.tags:
            snippet["tags"] = list(settings.tags)
        status: dict[str, JsonValue] = {
            "privacyStatus": privacy,
            "embeddable": True,
            "license": "youtube",
            "selfDeclaredMadeForKids": settings.made_for_kids,
        }
        if settings.contains_synthetic_media is not None:
            status["containsSyntheticMedia"] = settings.contains_synthetic_media
        body: dict[str, JsonValue] = {"snippet": snippet, "status": status}
        query = urlencode({"uploadType": "resumable", "part": "snippet,status"})
        response = await self.http.request(
            "POST",
            f"{UPLOAD_BASE}/videos?{query}",
            headers={
                **bearer(context.tokens),
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(video.size_bytes),
                "X-Upload-Content-Type": video.content_type,
            },
            content=orjson.dumps(body),
        )
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        state: dict[str, JsonValue] = {
            "sessionUri": session_uri_of(response),
            "total": video.size_bytes,
            "contentType": video.content_type,
            "privacyStatus": privacy,
            "requestedPrivacy": settings.privacy_status,
        }
        return UploadHandle(state=state, bytes_sent=0)

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        if handle.completed:
            return handle
        video = require_video(request)
        state = dict(handle.state)
        session_uri = state_text(state, "sessionUri")
        content_type = state_text(state, "contentType")
        if session_uri is None or content_type is None or state.get("total") != video.size_bytes:
            raise invalid_request("invalidVideoMetadata", "The upload session does not match the video.")
        total = video.size_bytes
        progress = await self._query_progress(context.tokens, session_uri, total)
        finished = progress.video
        if finished is None:
            source = video.stream
            if source is None:
                raise invalid_request("mediaBodyRequired", "A video to upload is required.")
            finished = await self._transfer(context.tokens, state, source, total, progress.received, sink)
        done_state: dict[str, JsonValue] = {**state, "videoId": finished.id}
        if finished.status is not None and finished.status.privacy_status:
            done_state["reportedPrivacy"] = finished.status.privacy_status
        done = UploadHandle(state=done_state, bytes_sent=total, completed=True)
        await sink.save(done)
        return done

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        video_id = state_text(handle.state, "videoId")
        if not handle.completed or video_id is None:
            raise ProviderRejectedError("youtube_upload_incomplete", "The video has not finished uploading.")
        warnings = self._privacy_warnings(handle.state)
        warnings.extend(await self._set_thumbnail(context.tokens, video_id, request.thumbnail))
        warnings.extend(await self._upload_captions(context, video_id, request))
        state: dict[str, JsonValue] = {
            "videoId": video_id,
            "format": "short" if is_short(request.video) else "video",
            "warnings": list(warnings),
        }
        reported = state_text(handle.state, "reportedPrivacy") or state_text(handle.state, "privacyStatus")
        if reported is not None:
            state["privacyStatus"] = reported
        return PublishResult(external_post_id=video_id, external_url=watch_url(video_id), state=state)

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        video_id = query.external_post_id or (
            state_text(query.handle.state, "videoId") if query.handle is not None else None
        )
        if video_id is not None:
            videos = await self._videos(context.tokens, [video_id])
            video = next((item for item in videos if item.id == video_id), None)
            return status_of(video) if video is not None else StatusResult(PostState.NOT_FOUND)
        if not query.title and not query.caption:
            return StatusResult(PostState.NOT_FOUND, detail="no_marker")
        uploads = await self._uploads_playlist(context)
        if uploads is None:
            return StatusResult(PostState.NOT_FOUND, detail="no_uploads_playlist")
        recent = await self._recent_video_ids(context.tokens, uploads)
        if not recent:
            return StatusResult(PostState.NOT_FOUND)
        matches = [video for video in await self._videos(context.tokens, recent) if matches_query(video, query)]
        if len(matches) == 1:
            return status_of(matches[0])
        return StatusResult(PostState.NOT_FOUND, detail="ambiguous_match" if matches else None)

    def classify_error(self, error: Exception, stage: Stage) -> ClassifiedError:
        classified = super().classify_error(error, stage)
        if classified.code in DAILY_QUOTA_CODES:
            return with_retry_after(classified, wait_until_quota_reset(self.clock.now()))
        return classified

    def _privacy_warnings(self, state: Mapping[str, JsonValue]) -> list[str]:
        sent = state_text(state, "privacyStatus")
        requested = state_text(state, "requestedPrivacy")
        reported = state_text(state, "reportedPrivacy")
        warnings: list[str] = []
        if requested is not None and sent is not None and requested != sent:
            warnings.append("privacy_forced_private")
        if reported is not None and sent is not None and reported != sent:
            warnings.append("privacy_locked_pending_audit")
        return warnings

    async def _channels(self, tokens: TokenSet) -> list[Channel]:
        query = urlencode({"part": "snippet,contentDetails,status", "mine": "true", "maxResults": MAX_PAGE_ITEMS})
        response = await self.http.request("GET", f"{API_BASE}/channels?{query}", headers=bearer(tokens))
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        return parse_model(response, ChannelList).items

    async def _uploads_playlist(self, context: AccountContext) -> str | None:
        known = context.metadata.get("uploadsPlaylistId")
        if isinstance(known, str) and known:
            return known
        channel = next(
            (item for item in await self._channels(context.tokens) if item.id == context.external_account_id), None
        )
        if channel is None or channel.content_details is None or channel.content_details.related_playlists is None:
            return None
        return channel.content_details.related_playlists.uploads

    async def _recent_video_ids(self, tokens: TokenSet, playlist_id: str) -> list[str]:
        query = urlencode({"part": "snippet", "playlistId": playlist_id, "maxResults": MAX_PAGE_ITEMS})
        response = await self.http.request("GET", f"{API_BASE}/playlistItems?{query}", headers=bearer(tokens))
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        ids: list[str] = []
        for item in parse_model(response, PlaylistItemList).items:
            resource = item.snippet.resource_id if item.snippet else None
            if resource is not None and resource.video_id:
                ids.append(resource.video_id)
        return ids

    async def _videos(self, tokens: TokenSet, ids: list[str]) -> list[Video]:
        query = urlencode({"part": "snippet,status,processingDetails", "id": ",".join(ids[:MAX_PAGE_ITEMS])})
        response = await self.http.request("GET", f"{API_BASE}/videos?{query}", headers=bearer(tokens))
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        return parse_model(response, VideoList).items

    async def _query_progress(self, tokens: TokenSet, session_uri: str, total: int) -> UploadProgress:
        response = await self.http.request(
            "PUT",
            session_uri,
            headers={**bearer(tokens), "Content-Range": f"bytes */{total}"},
            content=b"",
        )
        return read_progress(response, total)

    async def _transfer(  # noqa: PLR0913, PLR0917
        self,
        tokens: TokenSet,
        state: Mapping[str, JsonValue],
        source: MediaStream,
        total: int,
        offset: int,
        sink: CheckpointSink,
    ) -> Video:
        session_uri = state_text(state, "sessionUri") or ""
        content_type = state_text(state, "contentType") or "application/octet-stream"
        position = offset
        while True:
            reopened = False
            async with aclosing(read_chunks(source, position)) as chunks:
                async for start, chunk in chunks:
                    end = start + len(chunk)
                    if end > total:
                        raise invalid_request("invalidVideoMetadata", "The media is longer than its declared size.")
                    response = await self.http.request(
                        "PUT",
                        session_uri,
                        headers={
                            **bearer(tokens),
                            "Content-Type": content_type,
                            "Content-Range": f"bytes {start}-{end - 1}/{total}",
                        },
                        content=chunk,
                    )
                    progress = read_progress(response, total)
                    if progress.video is not None:
                        return progress.video
                    if progress.received <= start:
                        raise ProviderCallError("The platform stopped accepting upload data.")
                    position = progress.received
                    await sink.save(UploadHandle(state=dict(state), bytes_sent=position))
                    if position != end:
                        reopened = True
                        break
            if not reopened:
                if position < total:
                    raise invalid_request("invalidVideoMetadata", "The media is shorter than its declared size.")
                raise ProviderCallError("The platform did not confirm the final upload chunk.")

    async def _set_thumbnail(self, tokens: TokenSet, video_id: str, thumbnail: MediaSource | None) -> list[str]:
        if thumbnail is None:
            return []
        if thumbnail.stream is None or thumbnail.size_bytes > MAX_THUMBNAIL_BYTES:
            return ["thumbnail_unavailable"]
        if thumbnail.content_type not in THUMBNAIL_TYPES:
            return ["thumbnail_unsupported"]
        try:
            body = await read_all(thumbnail.stream, MAX_THUMBNAIL_BYTES)
            response = await self.http.request(
                "POST",
                f"{UPLOAD_BASE}/thumbnails/set?{urlencode({'videoId': video_id})}",
                headers={**bearer(tokens), "Content-Type": thumbnail.content_type},
                content=body,
            )
            if response.status_code != HTTP_OK:
                raise error_from_response(response)
        except Exception as error:
            return [thumbnail_warning(self.classify_error(error, Stage.PUBLISH))]
        return []

    async def _upload_captions(self, context: AccountContext, video_id: str, request: PublishRequest) -> list[str]:
        subtitles = request.subtitles
        if not subtitles:
            return []
        if SCOPE_FORCE_SSL not in context.scopes:
            return ["captions_scope_missing"]
        if len(subtitles) > MAX_CAPTION_BYTES:
            return ["captions_too_large"]
        try:
            language = video_settings(request.settings).caption_language
            metadata: dict[str, JsonValue] = {
                "snippet": {"videoId": video_id, "language": language, "name": language, "isDraft": False}
            }
            boundary = secrets.token_hex(16)
            body = multipart_body(boundary, orjson.dumps(metadata), subtitles)
            response = await self.http.request(
                "POST",
                f"{UPLOAD_BASE}/captions?{urlencode({'uploadType': 'multipart', 'part': 'snippet'})}",
                headers={**bearer(context.tokens), "Content-Type": f"multipart/related; boundary={boundary}"},
                content=body,
            )
            if response.status_code == HTTP_CONFLICT:
                return []
            if response.status_code != HTTP_OK:
                raise error_from_response(response)
        except Exception:
            return ["captions_failed"]
        return []


def thumbnail_warning(classified: ClassifiedError) -> str:
    if classified.code == "permission_denied":
        return "thumbnail_not_permitted"
    if classified.error_class is ErrorClass.RATE_LIMITED:
        return "thumbnail_rate_limited"
    return "thumbnail_failed"


def multipart_body(boundary: str, metadata: bytes, media: bytes) -> bytes:
    head = f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
    middle = f"\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    return head + metadata + middle + media + tail


async def read_all(source: MediaStream, limit: int) -> bytes:
    collected = bytearray()
    async for part in source.open(0):
        collected.extend(part)
        if len(collected) > limit:
            raise invalid_request("invalidImage", "The image is larger than the platform allows.")
    return bytes(collected)


def matches_query(video: Video, query: StatusQuery) -> bool:
    snippet = video.snippet
    if snippet is None or snippet.published_at is None:
        return False
    if not query.window_start - MATCH_SLACK <= snippet.published_at <= query.window_end + MATCH_SLACK:
        return False
    if query.title and snippet.title != query.title:
        return False
    return not (query.caption and query.caption.strip() not in (snippet.description or ""))


def status_of(video: Video) -> StatusResult:
    status = video.status
    upload_status = status.upload_status if status else None
    if upload_status in {"failed", "rejected", "deleted"} and status is not None:
        reason = status.failure_reason or status.rejection_reason or upload_status
        return StatusResult(PostState.FAILED, video.id, watch_url(video.id), detail=safe_detail(reason))
    processing = video.processing_details.processing_status if video.processing_details else None
    if processing in {"failed", "terminated"}:
        return StatusResult(PostState.FAILED, video.id, watch_url(video.id), detail=f"processing_{processing}")
    detail = "processing" if upload_status == "uploaded" or processing == "processing" else None
    return StatusResult(PostState.PUBLISHED, video.id, watch_url(video.id), detail=detail)
