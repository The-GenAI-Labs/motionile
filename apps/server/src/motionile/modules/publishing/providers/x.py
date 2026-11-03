import secrets
import unicodedata
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Final
from urllib.parse import quote, urlencode

import orjson
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from motionile.core.clock import Clock, SystemClock
from motionile.core.http.safe_client import SafeResponse
from motionile.modules.publishing.counting import X_MAX_WEIGHTED_LENGTH, count_text, find_urls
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
)
from motionile.modules.publishing.providers.external_urls import safe_external_url
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets
from motionile.modules.publishing.providers.registry import provider_registry
from motionile.modules.publishing.providers.transfer import (
    Sleeper,
    basic_header,
    bearer_header,
    multipart_body,
    pause,
    read_range,
)

API_HOST: Final = "api.x.com"
API_BASE: Final = f"https://{API_HOST}/2"
AUTHORIZE_URL: Final = "https://x.com/i/oauth2/authorize"
TOKEN_URL: Final = f"{API_BASE}/oauth2/token"
REVOKE_URL: Final = f"{API_BASE}/oauth2/revoke"
STATUS_URL_PREFIX: Final = "https://x.com"
SEGMENT_BYTES: Final = 4 * 1024 * 1024
MAX_VIDEO_BYTES: Final = 8_000_000_000
MIN_VIDEO_MS: Final = 500
DEFAULT_MAX_VIDEO_MS: Final = 20 * 60 * 1000
MEDIA_CATEGORY: Final = "tweet_video"
MEDIA_TYPE: Final = "video/mp4"
MAX_HASHTAG_CHARS: Final = 100
STATUS_POLLS: Final = 20
MIN_POLL_DELAY: Final = 1.0
MAX_POLL_DELAY: Final = 15.0
DEFAULT_POLL_DELAY: Final = 2.0
MATCH_SLACK: Final = timedelta(minutes=2)
EARLIEST_END_DELAY: Final = timedelta(seconds=30)
LOOKUP_PAGE: Final = 10
USAGE_CAP_WAIT: Final = timedelta(hours=6)
POST_COST_USD: Final = 0.015
POST_WITH_URL_COST_USD: Final = 0.2
OWNED_READ_COST_USD: Final = 0.001
URL_MARKER: Final = "<url>"
HTTP_OK: Final = 200
HTTP_CREATED: Final = 201
HTTP_NOT_FOUND: Final = 404
HTTP_TOO_MANY_REQUESTS: Final = 429
SUCCESS: Final = frozenset(range(200, 300))

POST_ID_MISSING: Final = "post_id_missing"
MEDIA_PENDING: Final = "media_processing_pending"
MEDIA_FAILED: Final = "media_processing_failed"
DUPLICATE_CONTENT: Final = "duplicate_content"
VIDEO_TOO_LONG: Final = "video_too_long"
INVALID_REQUEST: Final = "invalid-request"
REFRESH_ROTATED_MISSING: Final = "x_refresh_token_missing"

DETAIL_CODES: Final[tuple[tuple[str, str], ...]] = (
    ("duplicate content", DUPLICATE_CONTENT),
    ("video longer than", VIDEO_TOO_LONG),
    ("longer than", VIDEO_TOO_LONG),
)

X_ERROR_RULES: Final[tuple[ErrorRule, ...]] = (
    ErrorRule(ErrorClass.TRANSIENT, "post_id_missing", platform_codes=frozenset({POST_ID_MISSING})),
    ErrorRule(ErrorClass.TRANSIENT, "media_processing_pending", platform_codes=frozenset({MEDIA_PENDING})),
    ErrorRule(ErrorClass.REJECTED, "media_processing_failed", platform_codes=frozenset({MEDIA_FAILED})),
    ErrorRule(ErrorClass.REJECTED, "duplicate_content", platform_codes=frozenset({DUPLICATE_CONTENT})),
    ErrorRule(ErrorClass.REJECTED, "video_too_long", platform_codes=frozenset({VIDEO_TOO_LONG})),
    ErrorRule(ErrorClass.RATE_LIMITED, "usage_capped", platform_codes=frozenset({"usage-capped"})),
    ErrorRule(ErrorClass.RATE_LIMITED, "rate_limit_exceeded", platform_codes=frozenset({"rate-limit-exceeded"})),
    ErrorRule(ErrorClass.AUTH, "token_revoked", platform_codes=frozenset({"invalid_grant", "invalid_token"})),
    ErrorRule(
        ErrorClass.AUTH,
        "permission_denied",
        platform_codes=frozenset({"client-forbidden", "not-authorized-for-resource", "unsupported-authentication"}),
    ),
    ErrorRule(ErrorClass.VALIDATION, "invalid_request", platform_codes=frozenset({INVALID_REQUEST})),
    ErrorRule(ErrorClass.VALIDATION, "not_found", platform_codes=frozenset({"resource-not-found"})),
    ErrorRule(ErrorClass.VALIDATION, "not_found", status_codes=frozenset({404})),
)


class SnakeModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class ProblemBody(SnakeModel):
    title: str | None = None
    detail: str | None = None
    type: str | None = None
    error: str | None = None
    error_description: str | None = None


class TokenResponse(SnakeModel):
    access_token: str
    refresh_token: str | None = None
    expires_in: int | None = None
    scope: str | None = None


class UserData(SnakeModel):
    id: str
    name: str | None = None
    username: str | None = None
    profile_image_url: str | None = None


class UserResponse(SnakeModel):
    data: UserData


class ProcessingError(SnakeModel):
    name: str | None = None
    message: str | None = None


class ProcessingInfo(SnakeModel):
    state: str | None = None
    check_after_secs: int | None = None
    error: ProcessingError | None = None


class MediaData(SnakeModel):
    id: str
    expires_after_secs: int | None = None
    processing_info: ProcessingInfo | None = None


class MediaResponse(SnakeModel):
    data: MediaData


class TweetData(SnakeModel):
    id: str
    text: str | None = None
    created_at: str | None = None


class TweetResponse(SnakeModel):
    data: TweetData | None = None


class TweetList(SnakeModel):
    data: list[TweetData] = Field(default_factory=list[TweetData])


def parse_model[ModelT: BaseModel](response: SafeResponse, model: type[ModelT]) -> ModelT:
    try:
        return model.model_validate_json(response.content)
    except ValidationError:
        raise ProviderCallError(
            "The platform answer could not be understood.", status_code=response.status_code
        ) from None


def problem_code(problem: ProblemBody) -> str | None:
    if problem.error:
        return problem.error
    if problem.detail:
        lowered = problem.detail.lower()
        for fragment, code in DETAIL_CODES:
            if fragment in lowered:
                return code
    if problem.type and "/" in problem.type:
        return problem.type.rstrip("/").rsplit("/", 1)[-1] or None
    return None


def require_client(config: ProviderConfig) -> ClientCredentials:
    if config.client is None:
        raise ProviderRejectedError("platform_not_configured", "The platform application is not configured.")
    return config.client


def invalid(message: str) -> ProviderCallError:
    return ProviderCallError(message, status_code=400, platform_code=INVALID_REQUEST)


def hashtag_words(hashtags: tuple[str, ...]) -> list[str]:
    words: list[str] = []
    for tag in hashtags:
        word = "".join(character for character in tag if character.isalnum() or character == "_")
        if word:
            words.append(word[:MAX_HASHTAG_CHARS])
    return words


def compose_text(caption: str | None, hashtags: tuple[str, ...]) -> str:
    tags = " ".join(f"#{word}" for word in hashtag_words(hashtags))
    text = "\n\n".join(part for part in ((caption or "").strip(), tags) if part)
    return unicodedata.normalize("NFC", text)


def checked_text(request: PublishRequest) -> str:
    text = compose_text(request.caption, request.hashtags)
    if count_text(CountingMethod.X_WEIGHTED, text) > X_MAX_WEIGHTED_LENGTH:
        raise invalid("The post text is longer than 280 weighted characters.")
    return text


def checked_video(video: MediaSource | None) -> MediaSource:
    if video is None or video.stream is None or video.size_bytes <= 0:
        raise invalid("A video to upload is required.")
    if video.content_type != MEDIA_TYPE:
        raise invalid("X accepts MP4 videos only.")
    if video.size_bytes > MAX_VIDEO_BYTES:
        raise invalid("The video is larger than X allows.")
    if video.duration_ms is not None and video.duration_ms < MIN_VIDEO_MS:
        raise invalid("The video is shorter than X allows.")
    return video


def setting_flag(settings: Mapping[str, JsonValue], key: str, default: bool | None) -> bool | None:
    value = settings.get(key)
    return value if isinstance(value, bool) else default


def state_text(state: Mapping[str, JsonValue], key: str) -> str | None:
    value = state.get(key)
    return value if isinstance(value, str) and value else None


def state_int(state: Mapping[str, JsonValue], key: str) -> int:
    value = state.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def state_flag(state: Mapping[str, JsonValue], key: str) -> bool:
    return state.get(key) is True


def status_url(handle: str | None, post_id: str) -> str:
    if handle:
        return f"{STATUS_URL_PREFIX}/{quote(handle.lstrip('@'), safe='')}/status/{quote(post_id, safe='')}"
    return f"{STATUS_URL_PREFIX}/i/status/{quote(post_id, safe='')}"


def comparable(text: str) -> str:
    normalized = unicodedata.normalize("NFC", text)
    pieces: list[str] = []
    cursor = 0
    for start, end in find_urls(normalized):
        pieces.append(normalized[cursor:start])
        pieces.append(URL_MARKER)
        cursor = end
    pieces.append(normalized[cursor:])
    return " ".join("".join(pieces).split())


def identity_of(user: UserData) -> AccountIdentity:
    avatar = user.profile_image_url
    return AccountIdentity(
        external_id=user.id,
        handle=user.username,
        display_name=user.name,
        avatar_url=safe_external_url(avatar),
        account_type="user",
    )


def iso_utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def poll_delay(info: ProcessingInfo) -> float:
    seconds = float(info.check_after_secs) if info.check_after_secs else DEFAULT_POLL_DELAY
    return min(max(seconds, MIN_POLL_DELAY), MAX_POLL_DELAY)


@provider_registry.register
class XProvider(OAuthPublisherProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.X,
        kind=ConnectionKind.OAUTH,
        allowed_hosts=(API_HOST,),
        uses_pkce=True,
        revocable=True,
    )
    error_rules = X_ERROR_RULES

    def __init__(self, config: ProviderConfig, http: ProviderHttp) -> None:
        super().__init__(config, http)
        self.http = RedactingHttp(http, client_secrets(config))
        self.clock: Clock = SystemClock()
        self.sleep: Sleeper = pause
        self.segment_bytes = SEGMENT_BYTES

    def authorization_url(self, request: AuthorizationRequest) -> str:
        client = require_client(self.config)
        if request.code_challenge is None:
            raise ProviderRejectedError("pkce_required", "X requires a PKCE challenge.")
        query = {
            "response_type": "code",
            "client_id": client.client_id,
            "redirect_uri": request.redirect_uri,
            "scope": " ".join(request.scopes),
            "state": request.state,
            "code_challenge": request.code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{AUTHORIZE_URL}?{urlencode(query, quote_via=quote)}"

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        client = require_client(self.config)
        if request.code is None or request.redirect_uri is None or request.code_verifier is None:
            raise ProviderRejectedError("authorization_denied", "The platform did not grant access.")
        response = await self.http.post_form(
            TOKEN_URL,
            {
                "grant_type": "authorization_code",
                "code": request.code,
                "redirect_uri": request.redirect_uri,
                "code_verifier": request.code_verifier.get_secret_value(),
                "client_id": client.client_id,
            },
            headers=basic_header(client.client_id, client.client_secret),
        )
        if response.status_code != HTTP_OK:
            raise self._failure(response)
        tokens = self._tokens_from(parse_model(response, TokenResponse), previous=None)
        if not set(request.scopes) <= set(tokens.scopes):
            raise ProviderRejectedError("x_scopes_missing", "X did not grant every permission Motionile needs.")
        if tokens.refresh_token is None:
            raise ProviderRejectedError(REFRESH_ROTATED_MISSING, "X did not allow Motionile to stay connected.")
        return ConnectResult((AccountDraft(identity_of(await self._me(tokens)), tokens),))

    async def refresh(self, context: AccountContext) -> TokenSet:
        client = require_client(self.config)
        previous = context.tokens
        if previous.refresh_token is None:
            raise ProviderCallError(
                "The connection has no refresh token.", status_code=400, platform_code="invalid_grant"
            )
        response = await self.http.post_form(
            TOKEN_URL,
            {
                "grant_type": "refresh_token",
                "refresh_token": previous.refresh_token.get_secret_value(),
                "client_id": client.client_id,
            },
            headers=basic_header(client.client_id, client.client_secret),
        )
        if response.status_code != HTTP_OK:
            raise self._failure(response)
        refreshed = parse_model(response, TokenResponse)
        if not refreshed.refresh_token:
            raise ProviderCallError(
                "X did not return a replacement refresh token.", status_code=400, platform_code="invalid_grant"
            )
        return self._tokens_from(refreshed, previous=previous)

    async def validate(self, context: AccountContext) -> ValidationResult:
        user = await self._me(context.tokens)
        if user.id != context.external_account_id:
            raise ProviderRejectedError("x_account_changed", "The token belongs to a different X account.")
        return ValidationResult(identity=identity_of(user), scopes=context.scopes)

    async def revoke(self, context: AccountContext) -> None:
        client = require_client(self.config)
        token = context.tokens.refresh_token or context.tokens.access_token
        response = await self.http.post_form(
            REVOKE_URL,
            {"token": token.get_secret_value(), "client_id": client.client_id},
            headers=basic_header(client.client_id, client.client_secret),
        )
        if response.status_code not in SUCCESS:
            raise self._failure(response)

    async def limits(self, context: AccountContext) -> ProviderLimits:
        del context
        return ProviderLimits(
            max_duration_ms=DEFAULT_MAX_VIDEO_MS,
            max_size_bytes=MAX_VIDEO_BYTES,
            details={
                "maxWeightedLength": X_MAX_WEIGHTED_LENGTH,
                "segmentBytes": self.segment_bytes,
                "costPerPostUsd": POST_COST_USD,
                "costPerPostWithUrlUsd": POST_WITH_URL_COST_USD,
                "ownedReadCostUsd": OWNED_READ_COST_USD,
                "durationLimitDependsOnPremium": True,
            },
        )

    async def prepare(self, context: AccountContext, request: PublishRequest) -> UploadHandle:
        video = checked_video(request.video)
        checked_text(request)
        return UploadHandle(state=await self._initialize(context.tokens, video.size_bytes), bytes_sent=0)

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        if handle.completed:
            return handle
        video = checked_video(request.video)
        state = dict(handle.state)
        if self._media_expired(state):
            state = await self._initialize(context.tokens, video.size_bytes)
            await sink.save(UploadHandle(state=dict(state), bytes_sent=0))
        await self._append_segments(context.tokens, video, state, sink)
        await self._finalize(context.tokens, state, sink)
        await self._await_ready(context.tokens, state)
        done = UploadHandle(state=state, bytes_sent=video.size_bytes, completed=True)
        await sink.save(done)
        return done

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        media_id = state_text(handle.state, "mediaId")
        if not handle.completed or media_id is None or not state_flag(handle.state, "ready"):
            raise ProviderRejectedError("x_upload_incomplete", "The video has not finished uploading.")
        text = checked_text(request)
        body: dict[str, JsonValue] = {"media": {"media_ids": [media_id]}}
        if text:
            body["text"] = text
        made_with_ai = setting_flag(request.settings, "made_with_ai", True)
        if made_with_ai is not None:
            body["made_with_ai"] = made_with_ai
        paid_partnership = setting_flag(request.settings, "paid_partnership", None)
        if paid_partnership is not None:
            body["paid_partnership"] = paid_partnership
        response = await self.http.request(
            "POST",
            f"{API_BASE}/tweets",
            headers={**bearer_header(context.tokens.access_token), "Content-Type": "application/json"},
            content=orjson.dumps(body),
        )
        if response.status_code != HTTP_CREATED:
            raise self._failure(response)
        created = parse_model(response, TweetResponse).data
        if created is None or not created.id:
            raise ProviderCallError(
                "The platform did not return the post identifier.",
                status_code=response.status_code,
                platform_code=POST_ID_MISSING,
            )
        return PublishResult(
            external_post_id=created.id,
            external_url=status_url(context.handle, created.id),
            state={"mediaId": media_id, "textContainsUrl": bool(find_urls(text))},
        )

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        if query.external_post_id:
            return await self._lookup(context, query.external_post_id)
        if not query.caption:
            return StatusResult(PostState.NOT_FOUND, detail="no_marker")
        return await self._search_timeline(context, query)

    def classify_error(self, error: Exception, stage: Stage) -> ClassifiedError:
        classified = super().classify_error(error, stage)
        if classified.code == "usage_capped":
            return replace(classified, retry_after=USAGE_CAP_WAIT)
        return classified

    def _failure(self, response: SafeResponse) -> ProviderCallError:
        try:
            problem = ProblemBody.model_validate_json(response.content)
        except ValidationError:
            return failure_from_response(response)
        failure = failure_from_response(
            response, platform_code=problem_code(problem), message=problem.detail or problem.error_description
        )
        reset = response.headers.get("x-rate-limit-reset")
        if response.status_code == HTTP_TOO_MANY_REQUESTS and reset is not None and reset.strip().isdigit():
            wait = timedelta(seconds=int(reset.strip())) - timedelta(seconds=self.clock.now().timestamp())
            failure.retry_after = max(wait, timedelta(seconds=1))
        return failure

    def _tokens_from(self, payload: TokenResponse, *, previous: TokenSet | None) -> TokenSet:
        lifetime = timedelta(seconds=payload.expires_in or 7200)
        scopes = tuple(payload.scope.split()) if payload.scope else (previous.scopes if previous else ())
        return TokenSet(
            access_token=SecretStr(payload.access_token),
            refresh_token=SecretStr(payload.refresh_token) if payload.refresh_token else None,
            expires_at=self.clock.now() + lifetime,
            scopes=scopes,
        )

    async def _me(self, tokens: TokenSet) -> UserData:
        response = await self.http.request(
            "GET",
            f"{API_BASE}/users/me?{urlencode({'user.fields': 'profile_image_url'})}",
            headers=bearer_header(tokens.access_token),
        )
        if response.status_code != HTTP_OK:
            raise self._failure(response)
        return parse_model(response, UserResponse).data

    async def _initialize(self, tokens: TokenSet, size: int) -> dict[str, JsonValue]:
        body = {"media_type": MEDIA_TYPE, "total_bytes": size, "media_category": MEDIA_CATEGORY}
        response = await self.http.request(
            "POST",
            f"{API_BASE}/media/upload/initialize",
            headers={**bearer_header(tokens.access_token), "Content-Type": "application/json"},
            content=orjson.dumps(body),
        )
        if response.status_code not in SUCCESS:
            raise self._failure(response)
        media = parse_model(response, MediaResponse).data
        lifetime = timedelta(seconds=media.expires_after_secs or 86_400)
        expires_at = self.clock.now() + lifetime
        return {
            "mediaId": media.id,
            "total": size,
            "segmentBytes": self.segment_bytes,
            "nextSegment": 0,
            "expiresAt": iso_utc(expires_at),
            "finalizeStarted": False,
            "finalized": False,
            "ready": False,
        }

    def _media_expired(self, state: Mapping[str, JsonValue]) -> bool:
        expires = state_text(state, "expiresAt")
        if expires is None:
            return False
        return self.clock.now() >= datetime.fromisoformat(expires)

    async def _append_segments(
        self, tokens: TokenSet, video: MediaSource, state: dict[str, JsonValue], sink: CheckpointSink
    ) -> None:
        source = video.stream
        if source is None or state_flag(state, "finalized"):
            return
        media_id = state_text(state, "mediaId") or ""
        total = video.size_bytes
        segment_bytes = state_int(state, "segmentBytes") or SEGMENT_BYTES
        segment = state_int(state, "nextSegment")
        while segment * segment_bytes < total:
            offset = segment * segment_bytes
            data = await read_range(source, offset, min(segment_bytes, total - offset))
            boundary = secrets.token_hex(16)
            response = await self.http.request(
                "POST",
                f"{API_BASE}/media/upload/{quote(media_id, safe='')}/append",
                headers={
                    **bearer_header(tokens.access_token),
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                },
                content=multipart_body(boundary, {"segment_index": str(segment)}, "media", MEDIA_TYPE, data),
            )
            if response.status_code not in SUCCESS:
                raise self._failure(response)
            segment += 1
            state["nextSegment"] = segment
            await sink.save(UploadHandle(state=dict(state), bytes_sent=min(segment * segment_bytes, total)))

    async def _finalize(self, tokens: TokenSet, state: dict[str, JsonValue], sink: CheckpointSink) -> None:
        if state_flag(state, "finalized"):
            return
        media_id = state_text(state, "mediaId") or ""
        total = state_int(state, "total")
        if state_flag(state, "finalizeStarted"):
            probe = await self._status_response(tokens, media_id)
            if probe.status_code == HTTP_OK:
                state["finalized"] = True
                state["ready"] = parse_model(probe, MediaResponse).data.processing_info is None
                await sink.save(UploadHandle(state=dict(state), bytes_sent=total))
                return
        state["finalizeStarted"] = True
        await sink.save(UploadHandle(state=dict(state), bytes_sent=total))
        response = await self.http.request(
            "POST",
            f"{API_BASE}/media/upload/{quote(media_id, safe='')}/finalize",
            headers=bearer_header(tokens.access_token),
            content=b"",
        )
        if response.status_code not in SUCCESS:
            raise self._failure(response)
        state["finalized"] = True
        info = parse_model(response, MediaResponse).data.processing_info
        if info is None:
            state["ready"] = True
        await sink.save(UploadHandle(state=dict(state), bytes_sent=total))

    async def _await_ready(self, tokens: TokenSet, state: dict[str, JsonValue]) -> None:
        if state_flag(state, "ready"):
            return
        media_id = state_text(state, "mediaId") or ""
        for _ in range(STATUS_POLLS):
            info = await self._status_info(tokens, media_id)
            if info is None or info.state == "succeeded":
                state["ready"] = True
                return
            if info.state == "failed":
                message = info.error.message if info.error and info.error.message else "X could not process the video."
                raise ProviderCallError(message, status_code=400, platform_code=MEDIA_FAILED)
            await self.sleep(poll_delay(info))
        raise ProviderCallError("X is still processing the video.", status_code=504, platform_code=MEDIA_PENDING)

    async def _status_response(self, tokens: TokenSet, media_id: str) -> SafeResponse:
        query = urlencode({"command": "STATUS", "media_id": media_id})
        return await self.http.request(
            "GET", f"{API_BASE}/media/upload?{query}", headers=bearer_header(tokens.access_token)
        )

    async def _status_info(self, tokens: TokenSet, media_id: str) -> ProcessingInfo | None:
        response = await self._status_response(tokens, media_id)
        if response.status_code != HTTP_OK:
            raise self._failure(response)
        return parse_model(response, MediaResponse).data.processing_info

    async def _lookup(self, context: AccountContext, post_id: str) -> StatusResult:
        response = await self.http.request(
            "GET",
            f"{API_BASE}/tweets/{quote(post_id, safe='')}",
            headers=bearer_header(context.tokens.access_token),
        )
        if response.status_code == HTTP_NOT_FOUND:
            return StatusResult(PostState.NOT_FOUND)
        if response.status_code != HTTP_OK:
            raise self._failure(response)
        found = parse_model(response, TweetResponse).data
        if found is None:
            return StatusResult(PostState.NOT_FOUND)
        return StatusResult(PostState.PUBLISHED, found.id, status_url(context.handle, found.id))

    async def _search_timeline(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        now = self.clock.now()
        end = min(query.window_end + MATCH_SLACK, now - EARLIEST_END_DELAY)
        start = query.window_start - MATCH_SLACK
        if end <= start:
            return StatusResult(PostState.NOT_FOUND, detail="window_not_open")
        parameters = urlencode(
            {
                "max_results": LOOKUP_PAGE,
                "start_time": iso_utc(start),
                "end_time": iso_utc(end),
                "exclude": "replies,retweets",
            }
        )
        response = await self.http.request(
            "GET",
            f"{API_BASE}/users/{quote(context.external_account_id, safe='')}/tweets?{parameters}",
            headers=bearer_header(context.tokens.access_token),
        )
        if response.status_code != HTTP_OK:
            raise self._failure(response)
        expected = comparable(query.caption or "")
        matches = [
            item for item in parse_model(response, TweetList).data if comparable(item.text or "").startswith(expected)
        ]
        if len(matches) == 1:
            return StatusResult(PostState.PUBLISHED, matches[0].id, status_url(context.handle, matches[0].id))
        return StatusResult(PostState.NOT_FOUND, detail="ambiguous_match" if matches else None)
