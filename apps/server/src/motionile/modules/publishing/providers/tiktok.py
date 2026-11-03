from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Final
from urllib.parse import quote, urlencode, urlsplit

import orjson
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from motionile.core.clock import Clock, SystemClock
from motionile.core.http.safe_client import SafeResponse
from motionile.modules.publishing.counting import count_text
from motionile.modules.publishing.domain import ConnectionKind, CountingMethod, Platform
from motionile.modules.publishing.providers.base import (
    AccountContext,
    AccountDraft,
    AccountIdentity,
    AuthorizationRequest,
    CheckpointSink,
    ClientCredentials,
    ConnectRequest,
    ConnectResult,
    JsonValue,
    MediaSource,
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
    failure_from_response,
    safe_detail,
)
from motionile.modules.publishing.providers.external_urls import safe_external_url
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets
from motionile.modules.publishing.providers.registry import provider_registry
from motionile.modules.publishing.providers.transfer import Sleeper, bearer_header, pause, read_range

API_HOST: Final = "open.tiktokapis.com"
UPLOAD_HOST: Final = "open-upload.tiktokapis.com"
API_BASE: Final = f"https://{API_HOST}/v2"
AUTHORIZE_URL: Final = "https://www.tiktok.com/v2/auth/authorize/"
TOKEN_URL: Final = f"{API_BASE}/oauth/token/"
REVOKE_URL: Final = f"{API_BASE}/oauth/revoke/"
CREATOR_INFO_URL: Final = f"{API_BASE}/post/publish/creator_info/query/"
INIT_URL: Final = f"{API_BASE}/post/publish/video/init/"
STATUS_URL: Final = f"{API_BASE}/post/publish/status/fetch/"
USER_INFO_URL: Final = f"{API_BASE}/user/info/"
VIDEO_LIST_URL: Final = f"{API_BASE}/video/list/"
PROFILE_URL: Final = "https://www.tiktok.com/@"
JSON_HEADERS: Final = {"Content-Type": "application/json; charset=UTF-8"}

FILE_UPLOAD: Final = "FILE_UPLOAD"
PULL_FROM_URL: Final = "PULL_FROM_URL"
SELF_ONLY: Final = "SELF_ONLY"
PRIVACY_LEVELS: Final = ("PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", SELF_ONLY)
VIDEO_TYPES: Final = frozenset({"video/mp4", "video/quicktime", "video/webm"})
MAX_TITLE_UTF16_UNITS: Final = 2_200
MAX_VIDEO_BYTES: Final = 4 * 1000 * 1000 * 1000
MIN_DIMENSION: Final = 360
MAX_DIMENSION: Final = 4_096
CHUNK_BYTES: Final = 10_000_000
UPLOAD_URL_LIFETIME: Final = timedelta(minutes=55)
DEFAULT_ACCESS_LIFETIME: Final = 86_400
PUBLISH_POLL_DELAYS: Final = (0.0, 3.0, 5.0, 8.0, 13.0, 20.0)
MATCH_SLACK: Final = timedelta(minutes=10)
LIST_PAGE: Final = 20
MAX_HASHTAG_CHARS: Final = 100
DAILY_WAIT: Final = timedelta(hours=24)
RATE_LIMIT_WAIT: Final = timedelta(seconds=90)
REQUIRED_SCOPE: Final = "video.publish"
LIST_SCOPE: Final = "video.list"
HTTP_OK: Final = 200
SUCCESS: Final = frozenset(range(200, 300))

PUBLISH_PENDING: Final = "publish_pending"
UPLOAD_INCOMPLETE: Final = "tiktok_upload_incomplete"
INVALID_PARAM: Final = "invalid_param"
PRIVACY_MISMATCH: Final = "privacy_level_option_mismatch"
DAILY_CODES: Final = frozenset({"spam_risk_too_many_posts", "reached_active_user_cap"})

TIKTOK_ERROR_RULES: Final[tuple[ErrorRule, ...]] = (
    ErrorRule(ErrorClass.TRANSIENT, "publish_pending", platform_codes=frozenset({PUBLISH_PENDING})),
    ErrorRule(
        ErrorClass.AUTH,
        "token_invalid",
        platform_codes=frozenset({"access_token_invalid", "invalid_grant", "invalid_token", "auth_removed"}),
    ),
    ErrorRule(ErrorClass.AUTH, "scope_not_authorized", platform_codes=frozenset({"scope_not_authorized"})),
    ErrorRule(
        ErrorClass.VALIDATION,
        "invalid_request",
        platform_codes=frozenset(
            {
                INVALID_PARAM,
                "invalid_publish_id",
                PRIVACY_MISMATCH,
                "url_ownership_unverified",
                "duration_check_failed",
                "frame_rate_check_failed",
                "picture_size_check_failed",
                "invalid_file_upload",
                "file_format_check_failed",
            }
        ),
    ),
    ErrorRule(
        ErrorClass.REJECTED,
        "unaudited_client",
        platform_codes=frozenset({"unaudited_client_can_only_post_to_private_accounts"}),
    ),
    ErrorRule(
        ErrorClass.REJECTED,
        "posting_blocked",
        platform_codes=frozenset(
            {"spam_risk_user_banned_from_posting", "spam_risk_text", "spam_risk", "publish_cancelled"}
        ),
    ),
    ErrorRule(
        ErrorClass.RATE_LIMITED,
        "daily_limit_reached",
        platform_codes=frozenset({"spam_risk_too_many_posts", "reached_active_user_cap"}),
    ),
    ErrorRule(ErrorClass.RATE_LIMITED, "rate_limit_exceeded", platform_codes=frozenset({"rate_limit_exceeded"})),
    ErrorRule(
        ErrorClass.TRANSIENT,
        "platform_unavailable",
        platform_codes=frozenset({"internal_error", "internal", "video_pull_failed", "photo_pull_failed"}),
    ),
)


class SnakeModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class ApiError(SnakeModel):
    code: str = "ok"
    message: str = ""


class ErrorProbe(SnakeModel):
    error: ApiError | None = None


class TokenResponse(SnakeModel):
    access_token: str | None = None
    expires_in: int | None = None
    refresh_token: str | None = None
    refresh_expires_in: int | None = None
    open_id: str | None = None
    scope: str | None = None
    error: str | None = None
    error_description: str | None = None


class CreatorInfo(SnakeModel):
    creator_avatar_url: str | None = None
    creator_username: str | None = None
    creator_nickname: str | None = None
    privacy_level_options: list[str] = Field(default_factory=list[str])
    comment_disabled: bool = False
    duet_disabled: bool = False
    stitch_disabled: bool = False
    max_video_post_duration_sec: int | None = None


class CreatorInfoResponse(SnakeModel):
    data: CreatorInfo | None = None


class InitData(SnakeModel):
    publish_id: str
    upload_url: str | None = None


class InitResponse(SnakeModel):
    data: InitData | None = None


class StatusData(SnakeModel):
    status: str | None = None
    fail_reason: str | None = None
    uploaded_bytes: int | None = None
    publicaly_available_post_id: list[int] = Field(default_factory=list[int])


class StatusResponse(SnakeModel):
    data: StatusData | None = None


class UserProfile(SnakeModel):
    open_id: str | None = None
    avatar_url: str | None = None
    display_name: str | None = None


class UserData(SnakeModel):
    user: UserProfile | None = None


class UserInfoResponse(SnakeModel):
    data: UserData | None = None


class ListedVideo(SnakeModel):
    id: str
    title: str | None = None
    create_time: int | None = None
    share_url: str | None = None


class VideoListData(SnakeModel):
    videos: list[ListedVideo] = Field(default_factory=list[ListedVideo])


class VideoListResponse(SnakeModel):
    data: VideoListData | None = None


@dataclass(frozen=True, slots=True)
class PostSettings:
    privacy_level: str
    disable_comment: bool
    disable_duet: bool
    disable_stitch: bool
    brand_content_toggle: bool
    brand_organic_toggle: bool
    is_aigc: bool
    cover_timestamp_ms: int | None


@dataclass(frozen=True, slots=True)
class ChunkPlan:
    chunk_bytes: int
    count: int


def invalid(message: str) -> ProviderCallError:
    return ProviderCallError(message, status_code=400, platform_code=INVALID_PARAM)


def require_client(config: ProviderConfig) -> ClientCredentials:
    if config.client is None:
        raise ProviderRejectedError("platform_not_configured", "The platform application is not configured.")
    return config.client


def flag_setting(settings: Mapping[str, JsonValue], key: str) -> bool:
    value = settings.get(key)
    if not isinstance(value, bool):
        raise invalid(f"The setting {key} must be true or false.")
    return value


def post_settings(settings: Mapping[str, JsonValue]) -> PostSettings:
    privacy = settings.get("privacy_level")
    if not isinstance(privacy, str) or privacy not in PRIVACY_LEVELS:
        raise invalid("A privacy choice is required and has no default.")
    cover = settings.get("video_cover_timestamp_ms")
    aigc = settings.get("is_aigc")
    return PostSettings(
        privacy_level=privacy,
        disable_comment=flag_setting(settings, "disable_comment"),
        disable_duet=flag_setting(settings, "disable_duet"),
        disable_stitch=flag_setting(settings, "disable_stitch"),
        brand_content_toggle=flag_setting(settings, "brand_content_toggle"),
        brand_organic_toggle=flag_setting(settings, "brand_organic_toggle"),
        is_aigc=aigc if isinstance(aigc, bool) else True,
        cover_timestamp_ms=cover if isinstance(cover, int) and not isinstance(cover, bool) and cover >= 0 else None,
    )


def hashtag_words(hashtags: tuple[str, ...]) -> list[str]:
    words: list[str] = []
    for tag in hashtags:
        word = "".join(character for character in tag if character.isalnum() or character == "_")
        if word:
            words.append(word[:MAX_HASHTAG_CHARS])
    return words


def compose_title(request: PublishRequest) -> str:
    tags = " ".join(f"#{word}" for word in hashtag_words(request.hashtags))
    title = " ".join(part for part in ((request.caption or request.title or "").strip(), tags) if part)
    if count_text(CountingMethod.UTF16, title) > MAX_TITLE_UTF16_UNITS:
        raise invalid("The caption is longer than TikTok allows.")
    return title


def checked_video(video: MediaSource | None) -> MediaSource:
    if video is None or video.size_bytes <= 0 or (video.stream is None and not video.signed_url):
        raise invalid("A video to publish is required.")
    if video.content_type not in VIDEO_TYPES:
        raise invalid("TikTok accepts MP4, MOV and WebM videos only.")
    if video.size_bytes > MAX_VIDEO_BYTES:
        raise invalid("The video is larger than TikTok allows.")
    for dimension in (video.width, video.height):
        if dimension is not None and not MIN_DIMENSION <= dimension <= MAX_DIMENSION:
            raise invalid("The video dimensions are outside what TikTok accepts.")
    return video


def exceeds_creator_duration(video: MediaSource, creator: CreatorInfo) -> bool:
    limit = creator.max_video_post_duration_sec
    return limit is not None and video.duration_ms is not None and video.duration_ms > limit * 1000


def plan_chunks(size: int, chunk_bytes: int = CHUNK_BYTES) -> ChunkPlan:
    if size < 2 * chunk_bytes:
        return ChunkPlan(size, 1)
    return ChunkPlan(chunk_bytes, size // chunk_bytes)


def chunk_bounds(plan: ChunkPlan, index: int, total: int) -> tuple[int, int]:
    first = index * plan.chunk_bytes
    last = total - 1 if index == plan.count - 1 else first + plan.chunk_bytes - 1
    return first, last


def validated_upload_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != UPLOAD_HOST:
        raise ProviderCallError("The platform returned an unusable upload location.", status_code=502)
    return url


def state_text(state: Mapping[str, JsonValue], key: str) -> str | None:
    value = state.get(key)
    return value if isinstance(value, str) and value else None


def state_int(state: Mapping[str, JsonValue], key: str) -> int:
    value = state.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def state_object(state: Mapping[str, JsonValue], key: str) -> dict[str, JsonValue]:
    value = state.get(key)
    return dict(value) if isinstance(value, dict) else {}


def state_warnings(state: Mapping[str, JsonValue]) -> list[JsonValue]:
    value = state.get("warnings")
    return list(value) if isinstance(value, list) else []


def video_url(username: str | None, video_id: str) -> str | None:
    if not username:
        return None
    return f"{PROFILE_URL}{quote(username.lstrip('@'), safe='')}/video/{quote(video_id, safe='')}"


def effective_options(creator: CreatorInfo, *, audited: bool) -> tuple[str, ...]:
    options = tuple(item for item in creator.privacy_level_options if item in PRIVACY_LEVELS)
    if audited:
        return options
    return (SELF_ONLY,) if SELF_ONLY in options else ()


def identity_of(open_id: str, creator: CreatorInfo | None, profile: UserProfile | None) -> AccountIdentity:
    avatar = (creator.creator_avatar_url if creator else None) or (profile.avatar_url if profile else None)
    name = (creator.creator_nickname if creator else None) or (profile.display_name if profile else None)
    return AccountIdentity(
        external_id=open_id,
        handle=creator.creator_username if creator else None,
        display_name=name,
        avatar_url=safe_external_url(avatar),
        account_type="creator",
    )


@provider_registry.register
class TikTokProvider(OAuthPublisherProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.TIKTOK,
        kind=ConnectionKind.OAUTH,
        allowed_hosts=(API_HOST, UPLOAD_HOST),
        uses_pkce=False,
        revocable=True,
    )
    error_rules = TIKTOK_ERROR_RULES

    def __init__(self, config: ProviderConfig, http: ProviderHttp) -> None:
        super().__init__(config, http)
        self.http = RedactingHttp(http, client_secrets(config))
        self.clock: Clock = SystemClock()
        self.sleep: Sleeper = pause
        self.chunk_bytes = CHUNK_BYTES

    def authorization_url(self, request: AuthorizationRequest) -> str:
        client = require_client(self.config)
        query = {
            "client_key": client.client_id,
            "response_type": "code",
            "scope": ",".join(request.scopes),
            "redirect_uri": request.redirect_uri,
            "state": request.state,
        }
        if request.code_challenge is not None:
            query["code_challenge"] = request.code_challenge
            query["code_challenge_method"] = "S256"
        return f"{AUTHORIZE_URL}?{urlencode(query, quote_via=quote)}"

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        client = require_client(self.config)
        if request.code is None or request.redirect_uri is None:
            raise ProviderRejectedError("authorization_denied", "The platform did not grant access.")
        form = {
            "client_key": client.client_id,
            "client_secret": client.client_secret.get_secret_value(),
            "code": request.code,
            "grant_type": "authorization_code",
            "redirect_uri": request.redirect_uri,
        }
        if request.code_verifier is not None:
            form["code_verifier"] = request.code_verifier.get_secret_value()
        tokens = await self._token_request(form, previous=None)
        if REQUIRED_SCOPE not in tokens.scopes or not set(request.scopes) <= set(tokens.scopes):
            raise ProviderRejectedError(
                "tiktok_scopes_missing", "TikTok did not grant every permission Motionile needs."
            )
        open_id = tokens.extra.get("open_id")
        if not open_id:
            raise ProviderRejectedError("tiktok_identity_missing", "TikTok did not identify the account.")
        return ConnectResult((AccountDraft(await self._identity(tokens, open_id), tokens),))

    async def refresh(self, context: AccountContext) -> TokenSet:
        client = require_client(self.config)
        previous = context.tokens
        if previous.refresh_token is None:
            raise ProviderCallError(
                "The connection has no refresh token.", status_code=400, platform_code="invalid_grant"
            )
        return await self._token_request(
            {
                "client_key": client.client_id,
                "client_secret": client.client_secret.get_secret_value(),
                "grant_type": "refresh_token",
                "refresh_token": previous.refresh_token.get_secret_value(),
            },
            previous=previous,
        )

    async def validate(self, context: AccountContext) -> ValidationResult:
        identity = await self._identity(context.tokens, context.external_account_id)
        return ValidationResult(identity=identity, scopes=context.scopes)

    async def revoke(self, context: AccountContext) -> None:
        client = require_client(self.config)
        response = await self.http.post_form(
            REVOKE_URL,
            {
                "client_key": client.client_id,
                "client_secret": client.client_secret.get_secret_value(),
                "token": context.tokens.access_token.get_secret_value(),
            },
        )
        if response.status_code not in SUCCESS:
            raise failure_from_response(response)

    async def limits(self, context: AccountContext) -> ProviderLimits:
        creator = await self._creator_info(context.tokens)
        duration = creator.max_video_post_duration_sec
        return ProviderLimits(
            max_duration_ms=duration * 1000 if duration else None,
            max_size_bytes=MAX_VIDEO_BYTES,
            privacy_options=effective_options(creator, audited=self.config.audited),
            details={
                "audited": self.config.audited,
                "creatorPrivacyOptions": list(creator.privacy_level_options),
                "creatorUsername": creator.creator_username,
                "creatorNickname": creator.creator_nickname,
                "creatorAvatarUrl": creator.creator_avatar_url,
                "commentDisabled": creator.comment_disabled,
                "duetDisabled": creator.duet_disabled,
                "stitchDisabled": creator.stitch_disabled,
                "maxVideoPostDurationSec": duration,
                "titleMaxUtf16Units": MAX_TITLE_UTF16_UNITS,
            },
        )

    async def prepare(self, context: AccountContext, request: PublishRequest) -> UploadHandle:
        video = checked_video(request.video)
        settings = post_settings(request.settings)
        title = compose_title(request)
        creator = await self._creator_info(context.tokens)
        privacy, warnings = self._resolve_privacy(settings, creator)
        if exceeds_creator_duration(video, creator):
            raise invalid("The video is longer than this TikTok account may post.")
        post_info: dict[str, JsonValue] = {
            "title": title,
            "privacy_level": privacy,
            "disable_comment": settings.disable_comment or creator.comment_disabled,
            "disable_duet": settings.disable_duet or creator.duet_disabled,
            "disable_stitch": settings.disable_stitch or creator.stitch_disabled,
            "brand_content_toggle": settings.brand_content_toggle,
            "brand_organic_toggle": settings.brand_organic_toggle,
            "is_aigc": settings.is_aigc,
        }
        if settings.cover_timestamp_ms is not None:
            post_info["video_cover_timestamp_ms"] = settings.cover_timestamp_ms
        state = await self._initiate(context.tokens, video, post_info)
        state["warnings"] = list(warnings)
        state["requestedPrivacy"] = settings.privacy_level
        state["creatorUsername"] = creator.creator_username
        return UploadHandle(state=state, bytes_sent=0)

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        if handle.completed:
            return handle
        video = checked_video(request.video)
        state = dict(handle.state)
        if state_text(state, "source") == PULL_FROM_URL:
            done = UploadHandle(state=state, bytes_sent=video.size_bytes, completed=True)
            await sink.save(done)
            return done
        source = video.stream
        if source is None:
            raise invalid("A video to upload is required.")
        if self._upload_url_expired(state):
            post_info = state_object(state, "postInfo")
            fresh = await self._initiate(context.tokens, video, post_info)
            state = {**state, **fresh}
            await sink.save(UploadHandle(state=dict(state), bytes_sent=0))
        plan = ChunkPlan(state_int(state, "chunkBytes"), state_int(state, "totalChunks"))
        upload_url = validated_upload_url(state_text(state, "uploadUrl") or "")
        index = await self._resume_index(context.tokens, state, plan, video.size_bytes)
        while index < plan.count:
            first, last = chunk_bounds(plan, index, video.size_bytes)
            data = await read_range(source, first, last - first + 1)
            response = await self.http.request(
                "PUT",
                upload_url,
                headers={
                    "Content-Type": video.content_type,
                    "Content-Range": f"bytes {first}-{last}/{video.size_bytes}",
                },
                content=data,
            )
            if response.status_code not in SUCCESS:
                raise failure_from_response(response)
            index += 1
            state["nextChunk"] = index
            await sink.save(UploadHandle(state=dict(state), bytes_sent=last + 1))
        done = UploadHandle(state=state, bytes_sent=video.size_bytes, completed=True)
        await sink.save(done)
        return done

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        publish_id = state_text(handle.state, "publishId")
        if not handle.completed or publish_id is None:
            raise ProviderRejectedError(UPLOAD_INCOMPLETE, "The video has not finished uploading.")
        del request
        for delay in PUBLISH_POLL_DELAYS:
            if delay:
                await self.sleep(delay)
            result = self._result_of(await self._status(context.tokens, publish_id), handle.state, publish_id)
            if result is not None:
                return result
        raise ProviderCallError("TikTok is still processing the video.", status_code=504, platform_code=PUBLISH_PENDING)

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        state: Mapping[str, JsonValue] = query.handle.state if query.handle is not None else {}
        publish_id = state_text(state, "publishId") or query.external_post_id
        if publish_id is not None:
            return await self._status_result(context, state, publish_id)
        if LIST_SCOPE in context.scopes and query.caption:
            return await self._search_videos(context, query)
        return StatusResult(PostState.NOT_FOUND, detail="unresolvable")

    def classify_error(self, error: Exception, stage: Stage) -> ClassifiedError:
        classified = super().classify_error(error, stage)
        if classified.error_class is not ErrorClass.RATE_LIMITED:
            return classified
        wait = DAILY_WAIT if classified.code == "daily_limit_reached" else RATE_LIMIT_WAIT
        return replace(classified, retry_after=wait)

    def _resolve_privacy(self, settings: PostSettings, creator: CreatorInfo) -> tuple[str, list[str]]:
        options = tuple(creator.privacy_level_options)
        if settings.privacy_level not in options:
            raise ProviderCallError(
                "The chosen privacy level is not available for this TikTok account.",
                status_code=403,
                platform_code=PRIVACY_MISMATCH,
            )
        warnings: list[str] = []
        privacy = settings.privacy_level
        if not self.config.audited:
            if settings.brand_content_toggle or settings.brand_organic_toggle:
                raise ProviderRejectedError(
                    "tiktok_commercial_content_requires_audit",
                    "Commercial content cannot be posted until the TikTok application is audited.",
                )
            if SELF_ONLY not in options:
                raise ProviderCallError(
                    "Private posting is not available for this TikTok account.",
                    status_code=403,
                    platform_code=PRIVACY_MISMATCH,
                )
            if privacy != SELF_ONLY:
                warnings.append("privacy_forced_self_only")
            privacy = SELF_ONLY
        if settings.brand_content_toggle and privacy == SELF_ONLY:
            raise invalid("Branded content cannot be private.")
        return privacy, warnings

    async def _post_json(self, url: str, tokens: TokenSet, body: Mapping[str, JsonValue] | None) -> SafeResponse:
        return await self.http.request(
            "POST",
            url,
            headers={**bearer_header(tokens.access_token), **JSON_HEADERS},
            content=orjson.dumps(body) if body is not None else b"",
        )

    def _raise_for_error(self, response: SafeResponse) -> None:
        try:
            error = ErrorProbe.model_validate_json(response.content).error
        except ValidationError:
            error = None
        if error is not None and error.code != "ok":
            raise ProviderCallError(
                error.message or "The platform rejected the request.",
                status_code=response.status_code,
                platform_code=error.code,
            )
        if response.status_code not in SUCCESS:
            raise failure_from_response(response)

    def _parse[ModelT: BaseModel](self, response: SafeResponse, model: type[ModelT]) -> ModelT:
        try:
            return model.model_validate_json(response.content)
        except ValidationError:
            raise ProviderCallError(
                "The platform answer could not be understood.", status_code=response.status_code
            ) from None

    async def _token_request(self, form: dict[str, str], *, previous: TokenSet | None) -> TokenSet:
        response = await self.http.post_form(TOKEN_URL, form, headers={"Cache-Control": "no-cache"})
        payload = self._parse(response, TokenResponse)
        if payload.error or response.status_code not in SUCCESS or not payload.access_token:
            raise ProviderCallError(
                payload.error_description or "The platform rejected the token request.",
                status_code=response.status_code,
                platform_code=payload.error,
            )
        scopes = tuple(item for item in (payload.scope or "").split(",") if item) or (
            previous.scopes if previous else ()
        )
        refresh = payload.refresh_token or (
            previous.refresh_token.get_secret_value() if previous and previous.refresh_token else None
        )
        now = self.clock.now()
        extra: dict[str, str] = dict(previous.extra) if previous else {}
        if payload.open_id:
            extra["open_id"] = payload.open_id
        if payload.refresh_expires_in:
            extra["refresh_expires_at"] = (
                (now + timedelta(seconds=payload.refresh_expires_in)).astimezone(UTC).isoformat()
            )
        return TokenSet(
            access_token=SecretStr(payload.access_token),
            refresh_token=SecretStr(refresh) if refresh else None,
            expires_at=now + timedelta(seconds=payload.expires_in or DEFAULT_ACCESS_LIFETIME),
            scopes=scopes,
            extra=extra,
        )

    async def _creator_info(self, tokens: TokenSet) -> CreatorInfo:
        response = await self._post_json(CREATOR_INFO_URL, tokens, None)
        self._raise_for_error(response)
        parsed = self._parse(response, CreatorInfoResponse)
        if parsed.data is None:
            raise ProviderCallError("The platform returned no creator information.", status_code=response.status_code)
        return parsed.data

    async def _user_profile(self, tokens: TokenSet) -> UserProfile | None:
        query = urlencode({"fields": "open_id,avatar_url,display_name"})
        response = await self.http.request(
            "GET", f"{USER_INFO_URL}?{query}", headers=bearer_header(tokens.access_token)
        )
        self._raise_for_error(response)
        parsed = self._parse(response, UserInfoResponse)
        return parsed.data.user if parsed.data else None

    async def _identity(self, tokens: TokenSet, open_id: str) -> AccountIdentity:
        try:
            return identity_of(open_id, await self._creator_info(tokens), None)
        except ProviderCallError as error:
            if error.platform_code in {"access_token_invalid", "scope_not_authorized"}:
                raise
        return identity_of(open_id, None, await self._user_profile(tokens))

    async def _initiate(
        self, tokens: TokenSet, video: MediaSource, post_info: dict[str, JsonValue]
    ) -> dict[str, JsonValue]:
        pull = video.stream is None
        source_info: dict[str, JsonValue]
        plan = ChunkPlan(video.size_bytes, 1)
        if pull:
            source_info = {"source": PULL_FROM_URL, "video_url": video.signed_url or ""}
        else:
            plan = plan_chunks(video.size_bytes, self.chunk_bytes)
            source_info = {
                "source": FILE_UPLOAD,
                "video_size": video.size_bytes,
                "chunk_size": plan.chunk_bytes,
                "total_chunk_count": plan.count,
            }
        body: dict[str, JsonValue] = {"post_info": post_info, "source_info": source_info}
        response = await self._post_json(INIT_URL, tokens, body)
        self._raise_for_error(response)
        parsed = self._parse(response, InitResponse)
        if parsed.data is None:
            raise ProviderCallError("The platform returned no publish identifier.", status_code=response.status_code)
        state: dict[str, JsonValue] = {
            "publishId": parsed.data.publish_id,
            "source": PULL_FROM_URL if pull else FILE_UPLOAD,
            "postInfo": post_info,
            "privacyLevel": post_info.get("privacy_level"),
            "total": video.size_bytes,
            "chunkBytes": plan.chunk_bytes,
            "totalChunks": plan.count,
            "nextChunk": 0,
        }
        if not pull:
            state["uploadUrl"] = validated_upload_url(parsed.data.upload_url or "")
            state["uploadExpiresAt"] = (self.clock.now() + UPLOAD_URL_LIFETIME).astimezone(UTC).isoformat()
        return state

    def _upload_url_expired(self, state: Mapping[str, JsonValue]) -> bool:
        expires = state_text(state, "uploadExpiresAt")
        return expires is not None and self.clock.now() >= datetime.fromisoformat(expires)

    async def _resume_index(self, tokens: TokenSet, state: dict[str, JsonValue], plan: ChunkPlan, total: int) -> int:
        checkpoint = state_int(state, "nextChunk")
        if checkpoint == 0:
            return 0
        publish_id = state_text(state, "publishId") or ""
        reported = (await self._status(tokens, publish_id)).uploaded_bytes or 0
        if reported >= total:
            return plan.count
        return min(max(checkpoint, reported // plan.chunk_bytes), plan.count)

    async def _status(self, tokens: TokenSet, publish_id: str) -> StatusData:
        response = await self._post_json(STATUS_URL, tokens, {"publish_id": publish_id})
        self._raise_for_error(response)
        parsed = self._parse(response, StatusResponse)
        return parsed.data or StatusData()

    def _result_of(self, status: StatusData, state: Mapping[str, JsonValue], publish_id: str) -> PublishResult | None:
        if status.status == "FAILED":
            reason = safe_detail(status.fail_reason)
            raise ProviderCallError(
                f"TikTok could not publish the video ({reason or 'unknown reason'}).",
                status_code=HTTP_OK,
                platform_code=reason or "publish_failed",
            )
        if status.status != "PUBLISH_COMPLETE":
            return None
        identifiers = status.publicaly_available_post_id
        username = state_text(state, "creatorUsername")
        post_id = str(identifiers[0]) if identifiers else publish_id
        return PublishResult(
            external_post_id=post_id,
            external_url=video_url(username, post_id) if identifiers else None,
            state={
                "publishId": publish_id,
                "privacyLevel": state_text(state, "privacyLevel"),
                "publiclyAvailable": bool(identifiers),
                "warnings": state_warnings(state),
            },
        )

    async def _status_result(
        self, context: AccountContext, state: Mapping[str, JsonValue], publish_id: str
    ) -> StatusResult:
        try:
            status = await self._status(context.tokens, publish_id)
        except ProviderCallError as error:
            if error.platform_code == "invalid_publish_id":
                return StatusResult(PostState.NOT_FOUND, detail="invalid_publish_id")
            raise
        if status.status == "FAILED":
            return StatusResult(PostState.FAILED, publish_id, detail=safe_detail(status.fail_reason))
        if status.status == "PUBLISH_COMPLETE":
            result = self._result_of(status, state, publish_id)
            if result is not None:
                return StatusResult(PostState.PUBLISHED, result.external_post_id, result.external_url)
        return StatusResult(PostState.PROCESSING, publish_id, detail=safe_detail((status.status or "").lower()))

    async def _search_videos(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        fields = urlencode({"fields": "id,title,create_time,share_url"})
        response = await self._post_json(f"{VIDEO_LIST_URL}?{fields}", context.tokens, {"max_count": LIST_PAGE})
        self._raise_for_error(response)
        parsed = self._parse(response, VideoListResponse)
        expected = (query.caption or "").strip()
        matches = [
            video
            for video in (parsed.data.videos if parsed.data else [])
            if video.create_time is not None
            and query.window_start - MATCH_SLACK
            <= datetime.fromtimestamp(video.create_time, tz=UTC)
            <= query.window_end + MATCH_SLACK
            and (video.title or "").startswith(expected)
        ]
        if len(matches) == 1:
            return StatusResult(PostState.PUBLISHED, matches[0].id, safe_external_url(matches[0].share_url))
        return StatusResult(PostState.NOT_FOUND, detail="ambiguous_match" if matches else None)
