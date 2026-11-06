import re
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Final
from urllib.parse import quote, urlencode, urlsplit

import orjson
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from pydantic.alias_generators import to_camel

from motionile.core.clock import Clock, SystemClock
from motionile.core.http.safe_client import SafeResponse
from motionile.modules.publishing.counting import count_text
from motionile.modules.publishing.domain import ConnectionKind, CountingMethod, Platform
from motionile.modules.publishing.providers.article_content import caption_with_disclosure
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
from motionile.modules.publishing.scopes import PAGES_VARIANT

LINKEDIN_VERSION: Final = "202610"
RESTLI_PROTOCOL_VERSION: Final = "2.0.0"
API_HOST: Final = "api.linkedin.com"
WWW_HOST: Final = "www.linkedin.com"
REST_BASE: Final = f"https://{API_HOST}/rest"
USERINFO_URL: Final = f"https://{API_HOST}/v2/userinfo"
AUTHORIZE_URL: Final = f"https://{WWW_HOST}/oauth/v2/authorization"
TOKEN_URL: Final = f"https://{WWW_HOST}/oauth/v2/accessToken"
UPLOAD_PATH_PREFIX: Final = "/dms-uploads/"
FEED_URL: Final = f"https://{WWW_HOST}/feed/update/"
PERSON_URN_PREFIX: Final = "urn:li:person:"
ORGANIZATION_URN_PREFIX: Final = "urn:li:organization:"
MEMBER_ACCOUNT: Final = "member"
ORGANIZATION_ACCOUNT: Final = "organization"
ORGANIZATION_ROLE: Final = "ADMINISTRATOR"
MAX_ORGANIZATIONS: Final = 50
MIN_VIDEO_BYTES: Final = 76_800
MAX_VIDEO_BYTES: Final = 500_000_000
MIN_VIDEO_MS: Final = 3_000
MAX_VIDEO_MS: Final = 30 * 60 * 1000
MAX_COMMENTARY_CHARS: Final = 3_000
MAX_TITLE_CHARS: Final = 200
MAX_ALT_TEXT_CHARS: Final = 4_000
MAX_HASHTAG_CHARS: Final = 60
ACCESS_TOKEN_LIFETIME: Final = timedelta(days=60)
RESTART_BUDGET: Final = 1
PROCESSING_POLL_DELAYS: Final = (3.0, 5.0, 8.0, 13.0, 21.0, 30.0)
MATCH_SLACK: Final = timedelta(minutes=10)
FINDER_PAGE: Final = 10
VISIBILITY_MEMBER: Final = ("PUBLIC", "CONNECTIONS", "LOGGED_IN")
VISIBILITY_ORGANIZATION: Final = ("PUBLIC", "LOGGED_IN")
RESERVED_CHARACTERS: Final = "|{}@[]()<>#\\*_~"
VIDEO_CONTENT_TYPES: Final = frozenset({"video/mp4"})
HTTP_OK: Final = 200
HTTP_CREATED: Final = 201
HTTP_NO_CONTENT: Final = 204
HTTP_UNAUTHORIZED: Final = 401
HTTP_NOT_FOUND: Final = 404
SUCCESS: Final = frozenset({HTTP_OK, HTTP_CREATED, HTTP_NO_CONTENT})

RECONNECT_REQUIRED: Final = "reconnect_required"
UPLOAD_URL_EXPIRED: Final = "EXPIRED_UPLOAD_URL"
PROCESSING_PENDING: Final = "video_processing_pending"
POST_ID_MISSING: Final = "post_id_missing"
ETAG_MISSING: Final = "etag_missing"
UNRESOLVABLE: Final = "unresolvable"

LINKEDIN_ERROR_RULES: Final[tuple[ErrorRule, ...]] = (
    ErrorRule(ErrorClass.AUTH, "reconnect_required", platform_codes=frozenset({RECONNECT_REQUIRED})),
    ErrorRule(ErrorClass.TRANSIENT, "upload_session_expired", platform_codes=frozenset({UPLOAD_URL_EXPIRED})),
    ErrorRule(ErrorClass.TRANSIENT, "media_waiting_upload", platform_codes=frozenset({"MEDIA_ASSET_WAITING_UPLOAD"})),
    ErrorRule(ErrorClass.TRANSIENT, "video_processing_pending", platform_codes=frozenset({PROCESSING_PENDING})),
    ErrorRule(ErrorClass.TRANSIENT, "post_id_missing", platform_codes=frozenset({POST_ID_MISSING})),
    ErrorRule(ErrorClass.TRANSIENT, "etag_missing", platform_codes=frozenset({ETAG_MISSING})),
    ErrorRule(
        ErrorClass.REJECTED,
        "media_processing_failed",
        platform_codes=frozenset({"MEDIA_ASSET_PROCESSING_FAILED", "UPDATING_ASSET_FAILED"}),
    ),
    ErrorRule(
        ErrorClass.VALIDATION,
        "invalid_request",
        platform_codes=frozenset(
            {
                "INVALID_URN_TYPE",
                "INVALID_URN_ID",
                "MISSING_FIELD",
                "INVALID_VALUE_FOR_FIELD",
                "FIELD_LENGTH_TOO_LONG",
                "INVALID_VALUE_BLANK_FIELD",
                "INVALID_VIDEO_ID",
            }
        ),
    ),
    ErrorRule(ErrorClass.AUTH, "permission_denied", status_codes=frozenset({403})),
    ErrorRule(ErrorClass.REJECTED, "version_unsupported", status_codes=frozenset({426})),
    ErrorRule(ErrorClass.TRANSIENT, "write_conflict", status_codes=frozenset({409})),
    ErrorRule(ErrorClass.VALIDATION, "not_found", status_codes=frozenset({404})),
)


class SnakeModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore", frozen=True)


class ErrorBody(SnakeModel):
    code: str | None = None
    message: str | None = None
    error: str | None = None
    error_description: str | None = None


class TokenResponse(SnakeModel):
    access_token: str
    expires_in: int | None = None
    refresh_token: str | None = None
    scope: str | None = None


class UserInfo(SnakeModel):
    sub: str
    name: str | None = None
    picture: str | None = None


class OrganizationAcl(CamelModel):
    organization: str
    role: str | None = None
    state: str | None = None


class OrganizationAclList(CamelModel):
    elements: list[OrganizationAcl] = Field(default_factory=list[OrganizationAcl])


class Organization(CamelModel):
    localized_name: str | None = None
    vanity_name: str | None = None


class UploadInstruction(CamelModel):
    upload_url: str
    first_byte: int
    last_byte: int


class InitializedUpload(CamelModel):
    video: str
    upload_urls_expire_at: int | None = None
    upload_instructions: list[UploadInstruction] = Field(default_factory=list[UploadInstruction])
    upload_token: str = ""


class InitializeResponse(CamelModel):
    value: InitializedUpload


class VideoResource(CamelModel):
    status: str | None = None
    processing_failure_reason: str | None = None


class PostMedia(CamelModel):
    id: str | None = None


class PostContent(CamelModel):
    media: PostMedia | None = None


class PostResource(CamelModel):
    id: str | None = None
    commentary: str | None = None
    created_at: int | None = None
    published_at: int | None = None
    lifecycle_state: str | None = None
    content: PostContent | None = None


class PostList(CamelModel):
    elements: list[PostResource] = Field(default_factory=list[PostResource])


def parse_model[ModelT: BaseModel](response: SafeResponse, model: type[ModelT]) -> ModelT:
    try:
        return model.model_validate_json(response.content)
    except ValidationError:
        raise ProviderCallError(
            "The platform answer could not be understood.", status_code=response.status_code
        ) from None


def error_from_response(response: SafeResponse) -> ProviderCallError:
    try:
        body = ErrorBody.model_validate_json(response.content)
    except ValidationError:
        return failure_from_response(response)
    return failure_from_response(
        response, platform_code=body.code or body.error, message=body.message or body.error_description
    )


def reconnect_required() -> ProviderCallError:
    return ProviderCallError(
        "LinkedIn does not renew access tokens for this connection. The account must be reconnected.",
        status_code=HTTP_UNAUTHORIZED,
        platform_code=RECONNECT_REQUIRED,
    )


def require_client(config: ProviderConfig) -> ClientCredentials:
    if config.client is None:
        raise ProviderRejectedError("platform_not_configured", "The platform application is not configured.")
    return config.client


def escape_commentary(text: str) -> str:
    return "".join(f"\\{character}" if character in RESERVED_CHARACTERS else character for character in text)


def clean_hashtags(hashtags: tuple[str, ...]) -> list[str]:
    cleaned: list[str] = []
    for tag in hashtags:
        word = "".join(character for character in tag if character.isalnum())
        if word:
            cleaned.append(word[:MAX_HASHTAG_CHARS])
    return cleaned


def compose_plain_text(caption: str | None, hashtags: tuple[str, ...]) -> str:
    tags = " ".join(f"#{word}" for word in clean_hashtags(hashtags))
    return "\n\n".join(part for part in ((caption or "").strip(), tags) if part)


def compose_commentary(caption: str | None, hashtags: tuple[str, ...]) -> str:
    tags = " ".join(f"#{word}" for word in clean_hashtags(hashtags))
    body = escape_commentary((caption or "").strip())
    return "\n\n".join(part for part in (body, tags) if part)


def invalid(code: str, message: str) -> ProviderCallError:
    return ProviderCallError(message, status_code=400, platform_code=code)


def setting_text(settings: Mapping[str, JsonValue], key: str) -> str | None:
    value = settings.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else None


def author_urn(context: AccountContext) -> str:
    stored = context.metadata.get("authorUrn")
    if isinstance(stored, str) and stored:
        return stored
    prefix = ORGANIZATION_URN_PREFIX if context.account_type == ORGANIZATION_ACCOUNT else PERSON_URN_PREFIX
    return f"{prefix}{context.external_account_id}"


def is_organization(context: AccountContext) -> bool:
    return context.account_type == ORGANIZATION_ACCOUNT


def checked_visibility(context: AccountContext, request: PublishRequest) -> str:
    allowed = VISIBILITY_ORGANIZATION if is_organization(context) else VISIBILITY_MEMBER
    visibility = setting_text(request.settings, "visibility")
    if visibility is None or visibility not in allowed:
        raise invalid("INVALID_VALUE_FOR_FIELD", f"The visibility must be one of {', '.join(allowed)}.")
    return visibility


def checked_video(video: MediaSource | None) -> MediaSource:
    if video is None or video.stream is None:
        raise invalid("MISSING_FIELD", "A video to upload is required.")
    if video.content_type not in VIDEO_CONTENT_TYPES:
        raise invalid("INVALID_VALUE_FOR_FIELD", "LinkedIn accepts MP4 videos only.")
    if not MIN_VIDEO_BYTES <= video.size_bytes <= MAX_VIDEO_BYTES:
        raise invalid("INVALID_VALUE_FOR_FIELD", "The video size is outside what LinkedIn accepts.")
    if video.duration_ms is not None and not MIN_VIDEO_MS <= video.duration_ms <= MAX_VIDEO_MS:
        raise invalid("INVALID_VALUE_FOR_FIELD", "The video duration is outside what LinkedIn accepts.")
    return video


def checked_text(request: PublishRequest) -> str:
    plain = compose_plain_text(caption_with_disclosure(request.caption, request.settings), request.hashtags)
    if count_text(CountingMethod.CHARACTERS, plain) > MAX_COMMENTARY_CHARS:
        raise invalid("FIELD_LENGTH_TOO_LONG", "The post text is longer than LinkedIn allows.")
    title = (request.title or "").strip()
    if len(title) > MAX_TITLE_CHARS:
        raise invalid("FIELD_LENGTH_TOO_LONG", "The video title is longer than LinkedIn allows.")
    return plain


def validated_upload_url(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != WWW_HOST or not parts.path.startswith(UPLOAD_PATH_PREFIX):
        raise ProviderCallError("The platform returned an unusable upload location.", status_code=502)
    return url


def etag_of(response: SafeResponse) -> str:
    value: str | None = response.headers.get("etag")
    cleaned = value.strip().strip('"') if value else ""
    if not cleaned:
        raise ProviderCallError(
            "The platform did not confirm the uploaded part.", status_code=502, platform_code=ETAG_MISSING
        )
    return cleaned


def check_part_response(response: SafeResponse) -> None:
    if response.status_code in SUCCESS:
        return
    failure = error_from_response(response)
    if response.status_code in {HTTP_UNAUTHORIZED, HTTP_NOT_FOUND} or failure.platform_code == UPLOAD_URL_EXPIRED:
        raise ProviderCallError("The upload locations have expired.", status_code=400, platform_code=UPLOAD_URL_EXPIRED)
    raise failure


def feed_url(post_urn: str) -> str:
    return f"{FEED_URL}{quote(post_urn, safe=':')}/"


def millis_to_datetime(value: int | None) -> datetime | None:
    return datetime.fromtimestamp(value / 1000, tz=UTC) if value is not None else None


def state_text(state: Mapping[str, JsonValue], key: str) -> str | None:
    value = state.get(key)
    return value if isinstance(value, str) and value else None


def state_flag(state: Mapping[str, JsonValue], key: str) -> bool:
    return state.get(key) is True


def state_size(state: Mapping[str, JsonValue]) -> int:
    value = state.get("size")
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def state_etags(state: Mapping[str, JsonValue]) -> list[str]:
    value = state.get("etags")
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def state_parts(state: Mapping[str, JsonValue]) -> list[UploadInstruction]:
    value = state.get("parts")
    parts: list[UploadInstruction] = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        url, first, last = item.get("url"), item.get("first"), item.get("last")
        if isinstance(url, str) and isinstance(first, int) and isinstance(last, int):
            parts.append(UploadInstruction(upload_url=url, first_byte=first, last_byte=last))
    return parts


def next_utc_midnight(now: datetime) -> datetime:
    return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


def organization_urn_of(value: str) -> str | None:
    return (
        value if value.startswith(ORGANIZATION_URN_PREFIX) and value[len(ORGANIZATION_URN_PREFIX) :].isdigit() else None
    )


def member_identity(info: UserInfo) -> AccountIdentity:
    avatar = safe_external_url(info.picture)
    return AccountIdentity(
        external_id=info.sub,
        display_name=info.name,
        avatar_url=avatar,
        account_type=MEMBER_ACCOUNT,
        metadata={"authorUrn": f"{PERSON_URN_PREFIX}{info.sub}"},
    )


def organization_identity(urn: str, organization: Organization | None) -> AccountIdentity:
    identifier = urn[len(ORGANIZATION_URN_PREFIX) :]
    name = organization.localized_name if organization is not None else None
    return AccountIdentity(
        external_id=identifier,
        handle=organization.vanity_name if organization is not None else None,
        display_name=name or f"LinkedIn page {identifier}",
        account_type=ORGANIZATION_ACCOUNT,
        metadata={"authorUrn": urn},
    )


def tokens_from(payload: TokenResponse, *, now: datetime, previous: TokenSet | None) -> TokenSet:
    lifetime = timedelta(seconds=payload.expires_in) if payload.expires_in else ACCESS_TOKEN_LIFETIME
    refresh = (
        SecretStr(payload.refresh_token) if payload.refresh_token else (previous.refresh_token if previous else None)
    )
    scopes = tuple(item for item in re.split(r"[,\s]+", payload.scope or "") if item) or (
        previous.scopes if previous else ()
    )
    return TokenSet(
        access_token=SecretStr(payload.access_token),
        refresh_token=refresh,
        expires_at=now + lifetime,
        scopes=scopes,
    )


@provider_registry.register
class LinkedInProvider(OAuthPublisherProvider):
    descriptor = ProviderDescriptor(
        platform=Platform.LINKEDIN,
        kind=ConnectionKind.OAUTH,
        allowed_hosts=(API_HOST, WWW_HOST),
        variants=("default", PAGES_VARIANT),
        selects_account=True,
        revocable=False,
    )
    error_rules = LINKEDIN_ERROR_RULES

    def __init__(self, config: ProviderConfig, http: ProviderHttp) -> None:
        super().__init__(config, http)
        self.http = RedactingHttp(http, client_secrets(config))
        self.clock: Clock = SystemClock()
        self.sleep: Sleeper = pause
        self.version = config.api_version or LINKEDIN_VERSION

    def authorization_url(self, request: AuthorizationRequest) -> str:
        client = require_client(self.config)
        query = {
            "response_type": "code",
            "client_id": client.client_id,
            "redirect_uri": request.redirect_uri,
            "state": request.state,
            "scope": " ".join(request.scopes),
        }
        return f"{AUTHORIZE_URL}?{urlencode(query, quote_via=quote)}"

    async def connect(self, request: ConnectRequest) -> ConnectResult:
        tokens = await self._exchange_code(request)
        granted = set(tokens.scopes)
        if granted and not set(request.scopes) <= granted:
            raise ProviderRejectedError(
                "linkedin_scopes_missing", "LinkedIn did not grant every permission Motionile needs."
            )
        if request.variant == PAGES_VARIANT:
            return ConnectResult(
                tuple(AccountDraft(identity, tokens) for identity in await self._organization_identities(tokens))
            )
        info = await self._user_info(tokens)
        return ConnectResult((AccountDraft(member_identity(info), tokens),))

    async def refresh(self, context: AccountContext) -> TokenSet:
        previous = context.tokens
        if previous.refresh_token is None:
            raise reconnect_required()
        client = require_client(self.config)
        response = await self.http.post_form(
            TOKEN_URL,
            {
                "grant_type": "refresh_token",
                "refresh_token": previous.refresh_token.get_secret_value(),
                "client_id": client.client_id,
                "client_secret": client.client_secret.get_secret_value(),
            },
        )
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        return tokens_from(parse_model(response, TokenResponse), now=self.clock.now(), previous=previous)

    async def validate(self, context: AccountContext) -> ValidationResult:
        if is_organization(context):
            identities = await self._organization_identities(context.tokens)
            identity = next((item for item in identities if item.external_id == context.external_account_id), None)
            if identity is None:
                raise ProviderRejectedError("linkedin_page_missing", "The connected LinkedIn page is not reachable.")
        else:
            identity = member_identity(await self._user_info(context.tokens))
        return ValidationResult(identity=identity, scopes=context.scopes)

    async def limits(self, context: AccountContext) -> ProviderLimits:
        visibility = VISIBILITY_ORGANIZATION if is_organization(context) else VISIBILITY_MEMBER
        return ProviderLimits(
            max_duration_ms=MAX_VIDEO_MS,
            max_size_bytes=MAX_VIDEO_BYTES,
            privacy_options=visibility,
            details={
                "minDurationMs": MIN_VIDEO_MS,
                "minSizeBytes": MIN_VIDEO_BYTES,
                "commentaryMaxChars": MAX_COMMENTARY_CHARS,
                "apiVersion": self.version,
                "refreshSupported": context.tokens.refresh_token is not None,
                "tokenExpiresAt": context.tokens.expires_at.isoformat() if context.tokens.expires_at else None,
            },
        )

    async def prepare(self, context: AccountContext, request: PublishRequest) -> UploadHandle:
        video = checked_video(request.video)
        checked_text(request)
        checked_visibility(context, request)
        state = await self._initialize(context, video.size_bytes)
        return UploadHandle(state=state, bytes_sent=0)

    async def upload(
        self, context: AccountContext, handle: UploadHandle, request: PublishRequest, sink: CheckpointSink
    ) -> UploadHandle:
        if handle.completed:
            return handle
        video = checked_video(request.video)
        state = dict(handle.state)
        if self._upload_urls_expired(state):
            state = await self._restart(context, video, sink)
        try:
            state = await self._transfer(context, video, state, sink)
        except ProviderCallError as error:
            if error.platform_code != UPLOAD_URL_EXPIRED:
                raise
            state = await self._restart(context, video, sink)
            state = await self._transfer(context, video, state, sink)
        done = UploadHandle(state=state, bytes_sent=video.size_bytes, completed=True)
        await sink.save(done)
        return done

    async def publish(self, context: AccountContext, handle: UploadHandle, request: PublishRequest) -> PublishResult:
        video_urn = state_text(handle.state, "video")
        if not handle.completed or video_urn is None or not state_flag(handle.state, "available"):
            raise ProviderRejectedError("linkedin_upload_incomplete", "The video has not finished uploading.")
        visibility = checked_visibility(context, request)
        media: dict[str, JsonValue] = {"id": video_urn}
        title = (request.title or "").strip()
        if title:
            media["title"] = title
        alt_text = setting_text(request.settings, "alt_text")
        if alt_text:
            media["altText"] = alt_text[:MAX_ALT_TEXT_CHARS]
        body: dict[str, JsonValue] = {
            "author": author_urn(context),
            "commentary": compose_commentary(
                caption_with_disclosure(request.caption, request.settings), request.hashtags
            ),
            "visibility": visibility,
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "content": {"media": media},
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        response = await self.http.request(
            "POST", f"{REST_BASE}/posts", headers=self._api_headers(context.tokens), content=orjson.dumps(body)
        )
        if response.status_code != HTTP_CREATED:
            raise error_from_response(response)
        post_urn: str | None = response.headers.get("x-restli-id")
        if not post_urn:
            raise ProviderCallError(
                "The platform created the post but did not return its identifier.",
                status_code=HTTP_CREATED,
                platform_code=POST_ID_MISSING,
            )
        return PublishResult(
            external_post_id=post_urn,
            external_url=feed_url(post_urn),
            state={"video": video_urn, "visibility": visibility},
        )

    async def fetch_status(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        if not is_organization(context):
            return StatusResult(PostState.NOT_FOUND, detail=UNRESOLVABLE)
        if query.external_post_id:
            return await self._post_status(context, query.external_post_id)
        return await self._find_post(context, query)

    def classify_error(self, error: Exception, stage: Stage) -> ClassifiedError:
        classified = super().classify_error(error, stage)
        if classified.error_class is ErrorClass.RATE_LIMITED:
            now = self.clock.now()
            wait = max(next_utc_midnight(now) - now, timedelta(minutes=1))
            return replace(classified, retry_after=wait)
        return classified

    def _api_headers(self, tokens: TokenSet) -> dict[str, str]:
        return {
            **bearer_header(tokens.access_token),
            "Linkedin-Version": self.version,
            "X-Restli-Protocol-Version": RESTLI_PROTOCOL_VERSION,
            "Content-Type": "application/json",
        }

    async def _exchange_code(self, request: ConnectRequest) -> TokenSet:
        client = require_client(self.config)
        if request.code is None or request.redirect_uri is None:
            raise ProviderRejectedError("authorization_denied", "The platform did not grant access.")
        response = await self.http.post_form(
            TOKEN_URL,
            {
                "grant_type": "authorization_code",
                "code": request.code,
                "redirect_uri": request.redirect_uri,
                "client_id": client.client_id,
                "client_secret": client.client_secret.get_secret_value(),
            },
        )
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        return tokens_from(parse_model(response, TokenResponse), now=self.clock.now(), previous=None)

    async def _user_info(self, tokens: TokenSet) -> UserInfo:
        response = await self.http.request("GET", USERINFO_URL, headers=bearer_header(tokens.access_token))
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        return parse_model(response, UserInfo)

    async def _organization_identities(self, tokens: TokenSet) -> list[AccountIdentity]:
        query = urlencode(
            {
                "q": "roleAssignee",
                "role": ORGANIZATION_ROLE,
                "state": "APPROVED",
                "count": MAX_ORGANIZATIONS,
                "start": 0,
            }
        )
        response = await self.http.request(
            "GET", f"{REST_BASE}/organizationAcls?{query}", headers=self._api_headers(tokens)
        )
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        urns: list[str] = []
        for acl in parse_model(response, OrganizationAclList).elements:
            urn = organization_urn_of(acl.organization)
            if urn is not None and urn not in urns:
                urns.append(urn)
        if not urns:
            raise ProviderRejectedError("linkedin_no_pages", "This LinkedIn account does not administer any pages.")
        return [organization_identity(urn, await self._organization(tokens, urn)) for urn in urns]

    async def _organization(self, tokens: TokenSet, urn: str) -> Organization | None:
        identifier = urn[len(ORGANIZATION_URN_PREFIX) :]
        try:
            response = await self.http.request(
                "GET", f"{REST_BASE}/organizations/{identifier}", headers=self._api_headers(tokens)
            )
            if response.status_code != HTTP_OK:
                return None
            return parse_model(response, Organization)
        except ProviderCallError:
            return None

    async def _initialize(self, context: AccountContext, size: int) -> dict[str, JsonValue]:
        body = {
            "initializeUploadRequest": {
                "owner": author_urn(context),
                "fileSizeBytes": size,
                "uploadCaptions": False,
                "uploadThumbnail": False,
            }
        }
        response = await self.http.request(
            "POST",
            f"{REST_BASE}/videos?action=initializeUpload",
            headers=self._api_headers(context.tokens),
            content=orjson.dumps(body),
        )
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        value = parse_model(response, InitializeResponse).value
        if not value.upload_instructions:
            raise ProviderCallError("The platform returned no upload instructions.", status_code=502)
        parts: list[JsonValue] = [
            {"url": validated_upload_url(item.upload_url), "first": item.first_byte, "last": item.last_byte}
            for item in value.upload_instructions
        ]
        state: dict[str, JsonValue] = {
            "video": value.video,
            "parts": parts,
            "uploadToken": value.upload_token,
            "expiresAt": value.upload_urls_expire_at,
            "size": size,
            "etags": [],
            "finalizeStarted": False,
            "finalized": False,
            "available": False,
        }
        return state

    def _upload_urls_expired(self, state: dict[str, JsonValue]) -> bool:
        expires = state.get("expiresAt")
        if not isinstance(expires, int) or isinstance(expires, bool):
            return False
        return self.clock.now() >= datetime.fromtimestamp(expires / 1000, tz=UTC)

    async def _restart(self, context: AccountContext, video: MediaSource, sink: CheckpointSink) -> dict[str, JsonValue]:
        state = await self._initialize(context, video.size_bytes)
        await sink.save(UploadHandle(state=state, bytes_sent=0))
        return state

    async def _transfer(
        self, context: AccountContext, video: MediaSource, state: dict[str, JsonValue], sink: CheckpointSink
    ) -> dict[str, JsonValue]:
        current = dict(state)
        if not state_flag(current, "finalized"):
            await self._upload_parts(video, current, sink)
            await self._finalize(context, current, sink)
        if not state_flag(current, "available"):
            await self._await_available(context, current)
            await sink.save(UploadHandle(state=dict(current), bytes_sent=video.size_bytes))
        return current

    async def _upload_parts(self, video: MediaSource, state: dict[str, JsonValue], sink: CheckpointSink) -> None:
        source = video.stream
        parts = state_parts(state)
        etags = state_etags(state)
        if source is None:
            raise invalid("MISSING_FIELD", "A video to upload is required.")
        for index in range(len(etags), len(parts)):
            part = parts[index]
            length = part.last_byte - part.first_byte + 1
            data = await read_range(source, part.first_byte, length)
            response = await self.http.request(
                "PUT",
                validated_upload_url(part.upload_url),
                headers={"Content-Type": "application/octet-stream"},
                content=data,
            )
            check_part_response(response)
            etags.append(etag_of(response))
            state["etags"] = list(etags)
            await sink.save(UploadHandle(state=dict(state), bytes_sent=part.last_byte + 1))

    async def _finalize(self, context: AccountContext, state: dict[str, JsonValue], sink: CheckpointSink) -> None:
        video_urn = state_text(state, "video") or ""
        if state_flag(state, "finalizeStarted"):
            resource = await self._video_resource(context, video_urn)
            if resource.status in {"PROCESSING", "AVAILABLE", "PROCESSING_FAILED"}:
                state["finalized"] = True
                await sink.save(UploadHandle(state=dict(state), bytes_sent=state_size(state)))
                return
        state["finalizeStarted"] = True
        await sink.save(UploadHandle(state=dict(state), bytes_sent=state_size(state)))
        body = {
            "finalizeUploadRequest": {
                "video": video_urn,
                "uploadToken": state_text(state, "uploadToken") or "",
                "uploadedPartIds": state_etags(state),
            }
        }
        response = await self.http.request(
            "POST",
            f"{REST_BASE}/videos?action=finalizeUpload",
            headers=self._api_headers(context.tokens),
            content=orjson.dumps(body),
        )
        if response.status_code not in SUCCESS:
            raise error_from_response(response)
        state["finalized"] = True
        await sink.save(UploadHandle(state=dict(state), bytes_sent=state_size(state)))

    async def _await_available(self, context: AccountContext, state: dict[str, JsonValue]) -> None:
        video_urn = state_text(state, "video") or ""
        for delay in (0.0, *PROCESSING_POLL_DELAYS):
            if delay:
                await self.sleep(delay)
            resource = await self._video_resource(context, video_urn)
            if resource.status == "AVAILABLE":
                state["available"] = True
                return
            if resource.status == "PROCESSING_FAILED":
                raise ProviderCallError(
                    resource.processing_failure_reason or "LinkedIn could not process the video.",
                    status_code=400,
                    platform_code="MEDIA_ASSET_PROCESSING_FAILED",
                )
        raise ProviderCallError(
            "LinkedIn is still processing the video.", status_code=504, platform_code=PROCESSING_PENDING
        )

    async def _video_resource(self, context: AccountContext, video_urn: str) -> VideoResource:
        response = await self.http.request(
            "GET", f"{REST_BASE}/videos/{quote(video_urn, safe='')}", headers=self._api_headers(context.tokens)
        )
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        return parse_model(response, VideoResource)

    async def _post_status(self, context: AccountContext, post_urn: str) -> StatusResult:
        response = await self.http.request(
            "GET",
            f"{REST_BASE}/posts/{quote(post_urn, safe='')}?viewContext=AUTHOR",
            headers=self._api_headers(context.tokens),
        )
        if response.status_code == HTTP_NOT_FOUND:
            return StatusResult(PostState.NOT_FOUND)
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        return status_of(parse_model(response, PostResource), post_urn)

    async def _find_post(self, context: AccountContext, query: StatusQuery) -> StatusResult:
        listing = urlencode({"author": author_urn(context), "q": "author", "count": FINDER_PAGE, "sortBy": "CREATED"})
        response = await self.http.request(
            "GET",
            f"{REST_BASE}/posts?{listing}",
            headers={**self._api_headers(context.tokens), "X-RestLi-Method": "FINDER"},
        )
        if response.status_code != HTTP_OK:
            raise error_from_response(response)
        video_urn = state_text(query.handle.state, "video") if query.handle is not None else None
        matches = [post for post in parse_model(response, PostList).elements if matches_query(post, query, video_urn)]
        if len(matches) == 1 and matches[0].id:
            return status_of(matches[0], matches[0].id)
        return StatusResult(PostState.NOT_FOUND, detail="ambiguous_match" if matches else None)


def status_of(post: PostResource, post_urn: str) -> StatusResult:
    if post.lifecycle_state == "PUBLISHED":
        return StatusResult(PostState.PUBLISHED, post_urn, feed_url(post_urn))
    if post.lifecycle_state == "PUBLISH_REQUESTED":
        return StatusResult(PostState.PROCESSING, post_urn, feed_url(post_urn))
    return StatusResult(PostState.NOT_FOUND, post_urn, detail=safe_detail((post.lifecycle_state or "unknown").lower()))


def matches_query(post: PostResource, query: StatusQuery, video_urn: str | None) -> bool:
    created = millis_to_datetime(post.created_at or post.published_at)
    if created is None or not query.window_start - MATCH_SLACK <= created <= query.window_end + MATCH_SLACK:
        return False
    media = post.content.media if post.content else None
    if video_urn is not None and media is not None and media.id:
        return media.id == video_urn
    if query.caption:
        return (post.commentary or "").startswith(escape_commentary(query.caption.strip()))
    return False
