import asyncio
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import ClassVar, Final
from urllib.parse import urlencode, urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter, ValidationError, field_validator

from motionile.core.clock import Clock, SystemClock
from motionile.core.http.safe_client import SafeResponse
from motionile.modules.publishing.providers.base import (
    CheckpointSink,
    JsonValue,
    OAuthPublisherProvider,
    PostState,
    ProviderConfig,
    ProviderHttp,
    PublishRequest,
    StatusResult,
    UploadHandle,
)
from motionile.modules.publishing.providers.errors import (
    DEFAULT_RATE_LIMIT_WAIT,
    MAX_RETRY_AFTER,
    ClassifiedError,
    ErrorClass,
    ProviderCallError,
    ProviderRejectedError,
    Stage,
    parse_retry_after,
    safe_message,
)
from motionile.modules.publishing.providers.redaction import RedactingHttp, client_secrets

BUSINESS_USAGE_HEADER: Final = "x-business-use-case-usage"
HTTP_ERROR_FLOOR: Final = 400
MAX_STATE_DETAIL_CHARS: Final = 200
MAX_LIST_PAGES: Final = 5
LIST_PAGE_SIZE: Final = "50"
PERMISSION_CODE_RANGE: Final = range(200, 300)
NAMED_ERROR_PREFIX: Final = "THREADS_API__"
SUBCODE_PATTERN: Final = re.compile(r"\b(\d{7})\b")
MEDIA_NOT_READY: Final = "media_not_ready"
CONTAINER_EXPIRED: Final = "container_expired"
CONTAINER_ERROR: Final = "container_error"
CONTAINER_STATE_KEY: Final = "containerStatus"
POLL_COUNT_KEY: Final = "polls"
ERROR_DETAIL_KEY: Final = "containerError"

type Pause = Callable[[float], Awaitable[None]]
type JsonObject = dict[str, JsonValue]


async def real_pause(seconds: float) -> None:
    await asyncio.sleep(seconds)


class GraphModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, coerce_numbers_to_str=True)


class GraphErrorBody(GraphModel):
    message: str | None = None
    type: str | None = None
    code: int | None = None
    error_subcode: int | None = None
    error_user_msg: str | None = None

    @field_validator("code", "error_subcode", mode="before")
    @classmethod
    def read_number(cls, value: object) -> object:
        if isinstance(value, str) and value.lstrip("-").isdigit():
            return int(value)
        return value


class GraphErrorEnvelope(GraphModel):
    error: GraphErrorBody | str | None = None
    error_type: str | None = None
    error_message: str | None = None
    error_description: str | None = None


class Cursors(GraphModel):
    after: str | None = None


class Paging(GraphModel):
    cursors: Cursors | None = None
    next: str | None = None

    def next_cursor(self) -> str | None:
        if self.next is None or self.cursors is None:
            return None
        return self.cursors.after


class ObjectId(GraphModel):
    id: str


class PublishingQuota(GraphModel):
    quota_total: int | None = None
    quota_duration: int | None = None


class PublishingQuotaItem(GraphModel):
    quota_usage: int = 0
    config: PublishingQuota | None = None


class PublishingQuotaList(GraphModel):
    data: list[PublishingQuotaItem] = Field(default_factory=list[PublishingQuotaItem])


class TokenResponse(GraphModel):
    access_token: SecretStr
    expires_in: int | None = None
    user_id: str | None = None


@dataclass(frozen=True, slots=True)
class GraphErrorEntry:
    error_class: ErrorClass
    code: str
    definite: bool = False
    wait: timedelta | None = None


AUTH = ErrorClass.AUTH
RATE = ErrorClass.RATE_LIMITED
VALID = ErrorClass.VALIDATION
TRANSIENT = ErrorClass.TRANSIENT
REJECTED = ErrorClass.REJECTED

PERMISSION_ENTRY: Final = GraphErrorEntry(AUTH, "permission_missing")
DAILY_PUBLISH_WAIT: Final = timedelta(hours=24)
NOT_READY_WAIT: Final = timedelta(seconds=60)

CODE_TABLE: Final[Mapping[int, GraphErrorEntry]] = {
    190: GraphErrorEntry(AUTH, "token_invalid"),
    102: GraphErrorEntry(AUTH, "session_invalid"),
    10: PERMISSION_ENTRY,
    3: PERMISSION_ENTRY,
    4: GraphErrorEntry(RATE, "app_rate_limited"),
    17: GraphErrorEntry(RATE, "user_rate_limited"),
    32: GraphErrorEntry(RATE, "page_rate_limited"),
    341: GraphErrorEntry(RATE, "app_limit_reached"),
    613: GraphErrorEntry(RATE, "call_rate_limited"),
    1996: GraphErrorEntry(RATE, "inconsistent_volume"),
    80001: GraphErrorEntry(RATE, "page_usage_limited"),
    80002: GraphErrorEntry(RATE, "instagram_usage_limited"),
    9: GraphErrorEntry(RATE, "daily_publish_limit", definite=True, wait=DAILY_PUBLISH_WAIT),
    25: GraphErrorEntry(REJECTED, "account_restricted"),
    368: GraphErrorEntry(REJECTED, "policy_blocked"),
    100: GraphErrorEntry(VALID, "invalid_parameter"),
    506: GraphErrorEntry(VALID, "duplicate_post"),
    352: GraphErrorEntry(VALID, "unsupported_video_format"),
    382: GraphErrorEntry(VALID, "video_too_small"),
    36000: GraphErrorEntry(VALID, "image_too_large"),
    36003: GraphErrorEntry(VALID, "aspect_ratio_invalid"),
    36004: GraphErrorEntry(VALID, "caption_too_long"),
    1363040: GraphErrorEntry(VALID, "aspect_ratio_invalid"),
    1363127: GraphErrorEntry(VALID, "resolution_too_small"),
    1363128: GraphErrorEntry(VALID, "duration_out_of_range"),
    1363129: GraphErrorEntry(VALID, "frame_rate_invalid"),
    389: GraphErrorEntry(TRANSIENT, "media_fetch_failed", definite=True),
    9004: GraphErrorEntry(TRANSIENT, "media_fetch_failed", definite=True),
    9007: GraphErrorEntry(TRANSIENT, MEDIA_NOT_READY, definite=True, wait=NOT_READY_WAIT),
    1: GraphErrorEntry(TRANSIENT, "platform_unknown_error"),
    2: GraphErrorEntry(TRANSIENT, "platform_unavailable"),
    6001: GraphErrorEntry(TRANSIENT, "platform_unavailable"),
    -1: GraphErrorEntry(TRANSIENT, "platform_unknown_error"),
    -2: GraphErrorEntry(TRANSIENT, "platform_timeout"),
    24: GraphErrorEntry(TRANSIENT, "container_missing", definite=True),
}

SUBCODE_TABLE: Final[Mapping[int, GraphErrorEntry]] = {
    458: GraphErrorEntry(AUTH, "app_not_installed"),
    459: GraphErrorEntry(AUTH, "account_checkpointed"),
    460: GraphErrorEntry(AUTH, "password_changed"),
    463: GraphErrorEntry(AUTH, "token_expired"),
    464: GraphErrorEntry(AUTH, "account_unconfirmed"),
    467: GraphErrorEntry(AUTH, "token_revoked"),
    492: GraphErrorEntry(AUTH, "page_role_lost"),
    2207042: GraphErrorEntry(RATE, "daily_publish_limit", definite=True, wait=DAILY_PUBLISH_WAIT),
    2207050: GraphErrorEntry(REJECTED, "account_restricted"),
    2207051: GraphErrorEntry(REJECTED, "flagged_as_spam"),
    2207004: GraphErrorEntry(VALID, "image_too_large"),
    2207026: GraphErrorEntry(VALID, "unsupported_video_format"),
    2207010: GraphErrorEntry(VALID, "caption_too_long"),
    2207040: GraphErrorEntry(VALID, "too_many_mentions"),
    2207057: GraphErrorEntry(VALID, "thumb_offset_out_of_bounds"),
    2207023: GraphErrorEntry(VALID, "media_type_unknown"),
    2207009: GraphErrorEntry(VALID, "aspect_ratio_invalid"),
    2207027: GraphErrorEntry(TRANSIENT, MEDIA_NOT_READY, definite=True, wait=NOT_READY_WAIT),
    2207052: GraphErrorEntry(TRANSIENT, "media_fetch_failed", definite=True),
    2207003: GraphErrorEntry(TRANSIENT, "media_fetch_timeout", definite=True),
    2207020: GraphErrorEntry(TRANSIENT, CONTAINER_EXPIRED, definite=True),
    2207053: GraphErrorEntry(TRANSIENT, CONTAINER_ERROR, definite=True),
    2207001: GraphErrorEntry(TRANSIENT, "platform_unknown_error"),
    2207032: GraphErrorEntry(TRANSIENT, "container_creation_failed"),
    2207008: GraphErrorEntry(TRANSIENT, "container_missing", definite=True),
    2207006: GraphErrorEntry(TRANSIENT, "media_not_found", definite=True),
    1363040: GraphErrorEntry(VALID, "aspect_ratio_invalid"),
    1363127: GraphErrorEntry(VALID, "resolution_too_small"),
    1363128: GraphErrorEntry(VALID, "duration_out_of_range"),
    1363129: GraphErrorEntry(VALID, "frame_rate_invalid"),
}

NAMED_TABLE: Final[Mapping[str, GraphErrorEntry]] = {
    MEDIA_NOT_READY: GraphErrorEntry(TRANSIENT, MEDIA_NOT_READY, definite=True, wait=NOT_READY_WAIT),
    CONTAINER_EXPIRED: GraphErrorEntry(TRANSIENT, CONTAINER_EXPIRED, definite=True),
    CONTAINER_ERROR: GraphErrorEntry(TRANSIENT, CONTAINER_ERROR, definite=True),
}


def lookup_error(platform_code: str, names: Mapping[str, GraphErrorEntry] = NAMED_TABLE) -> GraphErrorEntry | None:
    named = names.get(platform_code) or NAMED_TABLE.get(platform_code)
    if named is not None:
        return named
    code_text, _, subcode_text = platform_code.partition("/")
    subcode = int(subcode_text) if subcode_text.isdigit() else None
    if subcode is not None and subcode in SUBCODE_TABLE:
        return SUBCODE_TABLE[subcode]
    try:
        code = int(code_text)
    except ValueError:
        return None
    if code in CODE_TABLE:
        return CODE_TABLE[code]
    if code in SUBCODE_TABLE:
        return SUBCODE_TABLE[code]
    return PERMISSION_ENTRY if code in PERMISSION_CODE_RANGE else None


class UsageEntry(GraphModel):
    estimated_time_to_regain_access: int = 0


USAGE_ADAPTER: Final = TypeAdapter(dict[str, list[UsageEntry]])


def regain_wait(headers: Mapping[str, str]) -> timedelta | None:
    raw = headers.get(BUSINESS_USAGE_HEADER)
    if raw is None:
        return None
    try:
        usage = USAGE_ADAPTER.validate_json(raw)
    except ValidationError:
        return None
    minutes = max((entry.estimated_time_to_regain_access for entries in usage.values() for entry in entries), default=0)
    if minutes <= 0:
        return None
    return min(timedelta(minutes=minutes), MAX_RETRY_AFTER)


def parse_error_envelope(response: SafeResponse) -> GraphErrorEnvelope | None:
    try:
        return GraphErrorEnvelope.model_validate_json(response.content)
    except ValidationError:
        return None


def platform_code_of(envelope: GraphErrorEnvelope) -> str | None:
    body = envelope.error
    if isinstance(body, GraphErrorBody):
        if body.type is not None and body.type.startswith(NAMED_ERROR_PREFIX):
            return body.type
        if body.code is not None and body.error_subcode is not None:
            return f"{body.code}/{body.error_subcode}"
        if body.code is not None:
            return str(body.code)
        return body.type
    return None


def message_of(envelope: GraphErrorEnvelope, status_code: int) -> str:
    body = envelope.error
    if isinstance(body, GraphErrorBody):
        return body.error_user_msg or body.message or f"The platform answered with status {status_code}."
    if isinstance(body, str):
        return envelope.error_description or body
    return envelope.error_message or f"The platform answered with status {status_code}."


def graph_failure(response: SafeResponse) -> ProviderCallError:
    headers = {name.lower(): value for name, value in response.headers.items()}
    envelope = parse_error_envelope(response)
    retry_after = regain_wait(headers) or parse_retry_after(headers)
    if envelope is None:
        return ProviderCallError(
            f"The platform answered with status {response.status_code}.",
            status_code=response.status_code,
            retry_after=retry_after,
        )
    return ProviderCallError(
        message_of(envelope, response.status_code),
        status_code=response.status_code,
        platform_code=platform_code_of(envelope),
        retry_after=retry_after,
    )


def unreadable_response() -> ProviderCallError:
    return ProviderCallError("The platform answered with a body that could not be read.", platform_code="unreadable")


def read_model[ModelT: BaseModel](response: SafeResponse, model: type[ModelT]) -> ModelT:
    if response.status_code >= HTTP_ERROR_FLOOR:
        raise graph_failure(response)
    try:
        return model.model_validate_json(response.content)
    except ValidationError:
        envelope = parse_error_envelope(response)
        if envelope is not None and envelope.error is not None:
            raise graph_failure(response) from None
        raise unreadable_response() from None


class GraphClient:
    def __init__(self, http: ProviderHttp, base_url: str, token: SecretStr | None = None) -> None:
        self._http = http
        self._base_url = base_url.rstrip("/")
        self._token = token

    def with_token(self, token: SecretStr) -> "GraphClient":
        return GraphClient(self._http, self._base_url, token)

    def url(self, path: str) -> str:
        return f"{self._base_url}/{path.lstrip('/')}"

    def _parameters(self, values: Mapping[str, str]) -> dict[str, str]:
        parameters = dict(values)
        if self._token is not None:
            parameters["access_token"] = self._token.get_secret_value()
        return parameters

    async def get[ModelT: BaseModel](
        self, path: str, model: type[ModelT], values: Mapping[str, str] | None = None
    ) -> ModelT:
        query = urlencode(values or {})
        url = f"{self.url(path)}?{query}" if query else self.url(path)
        headers = {"Authorization": f"Bearer {self._token.get_secret_value()}"} if self._token is not None else None
        response = await self._http.request("GET", url, headers=headers)
        return read_model(response, model)

    async def post[ModelT: BaseModel](
        self, path: str, model: type[ModelT], values: Mapping[str, str] | None = None
    ) -> ModelT:
        response = await self._http.post_form(self.url(path), self._parameters(values or {}))
        return read_model(response, model)


class ContainerPhase(StrEnum):
    IN_PROGRESS = "IN_PROGRESS"
    FINISHED = "FINISHED"
    PUBLISHED = "PUBLISHED"
    ERROR = "ERROR"
    EXPIRED = "EXPIRED"


@dataclass(frozen=True, slots=True)
class ContainerReading:
    phase: ContainerPhase
    detail: str | None = None
    platform_code: str | None = None


def phase_of(value: str | None) -> ContainerPhase:
    try:
        return ContainerPhase((value or "").upper())
    except ValueError:
        return ContainerPhase.IN_PROGRESS


def subcode_in(detail: str | None) -> str | None:
    if detail is None:
        return None
    found = SUBCODE_PATTERN.search(detail)
    return found.group(1) if found else None


def state_text(handle: UploadHandle, key: str) -> str | None:
    value = handle.state.get(key)
    return value if isinstance(value, str) and value else None


def state_count(handle: UploadHandle, key: str) -> int:
    value = handle.state.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def with_state(handle: UploadHandle, **values: JsonValue) -> UploadHandle:
    return replace(handle, state={**handle.state, **values})


async def await_container(
    *,
    read: Callable[[], Awaitable[ContainerReading]],
    handle: UploadHandle,
    sink: CheckpointSink,
    pause: Pause,
    delays: Sequence[float],
) -> UploadHandle:
    current = handle
    polls = state_count(handle, POLL_COUNT_KEY)
    for delay in delays:
        await pause(delay)
        reading = await read()
        polls += 1
        current = with_state(current, **{CONTAINER_STATE_KEY: reading.phase.value, POLL_COUNT_KEY: polls})
        if reading.phase is ContainerPhase.ERROR:
            detail = safe_message(reading.detail or "")[:MAX_STATE_DETAIL_CHARS]
            current = with_state(current, **{ERROR_DETAIL_KEY: detail})
        await sink.save(current)
        if reading.phase in {ContainerPhase.FINISHED, ContainerPhase.PUBLISHED}:
            completed = replace(current, completed=True)
            await sink.save(completed)
            return completed
        if reading.phase is ContainerPhase.ERROR:
            raise ProviderCallError(
                reading.detail or "The platform could not process the video.",
                platform_code=reading.platform_code or CONTAINER_ERROR,
            )
        if reading.phase is ContainerPhase.EXPIRED:
            raise ProviderCallError(
                "The platform dropped the upload before it was published.", platform_code=CONTAINER_EXPIRED
            )
    raise ProviderCallError("The platform is still processing the video.", platform_code=MEDIA_NOT_READY)


def unpublished_outcome(phase: ContainerPhase) -> StatusResult:
    if phase is ContainerPhase.IN_PROGRESS:
        return StatusResult(PostState.PROCESSING)
    if phase is ContainerPhase.FINISHED:
        return StatusResult(PostState.NOT_FOUND, detail="container_not_published")
    return StatusResult(PostState.FAILED, detail=phase.value.lower())


def signed_pull_url(request: PublishRequest, platform: str) -> str:
    video = request.video
    if video is None or not video.signed_url:
        raise ProviderRejectedError("signed_url_required", f"{platform} pulls the video from a signed address.")
    if urlsplit(video.signed_url).scheme != "https" or not video.signed_url.isascii():
        raise ProviderRejectedError(
            "video_url_invalid", f"{platform} needs an https video address made of ASCII characters only."
        )
    return video.signed_url


def needs_new_container(handle: UploadHandle, key: str) -> bool:
    status = state_text(handle, CONTAINER_STATE_KEY)
    return state_text(handle, key) is None or status in {ContainerPhase.ERROR.value, ContainerPhase.EXPIRED.value}


def normalize_hashtag(tag: str) -> str:
    return "#" + "".join(tag.lstrip("#").split())


def compose_text(caption: str | None, hashtags: Sequence[str]) -> str:
    tags = " ".join(normalize_hashtag(tag) for tag in hashtags if tag.strip("# \t\n"))
    parts = [part for part in ((caption or "").strip(), tags) if part]
    return "\n\n".join(parts)


def normalized(text: str) -> str:
    return " ".join(text.split()).casefold()


def caption_matches(expected: str | None, actual: str | None) -> bool:
    if not expected or not actual:
        return False
    wanted = normalized(expected)
    return bool(wanted) and normalized(actual).startswith(wanted)


def parse_graph_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def in_window(value: datetime | None, start: datetime, end: datetime) -> bool:
    return value is not None and start <= value <= end


def unix(value: datetime) -> str:
    return str(int(value.timestamp()))


class GraphProvider(OAuthPublisherProvider):
    error_names: ClassVar[Mapping[str, GraphErrorEntry]] = {}

    def __init__(self, config: ProviderConfig, http: ProviderHttp) -> None:
        super().__init__(config, http)
        self.http = RedactingHttp(http, client_secrets(config))
        self.clock: Clock = SystemClock()
        self.pause: Pause = real_pause

    def classify_error(self, error: Exception, stage: Stage) -> ClassifiedError:
        if isinstance(error, ProviderCallError) and not error.transport and error.platform_code is not None:
            entry = lookup_error(error.platform_code, self.error_names)
            if entry is not None:
                return self.classified_from(entry, error)
        return super().classify_error(error, stage)

    @staticmethod
    def classified_from(entry: GraphErrorEntry, failure: ProviderCallError) -> ClassifiedError:
        retry_after = failure.retry_after or entry.wait
        if entry.error_class is ErrorClass.RATE_LIMITED:
            retry_after = retry_after or DEFAULT_RATE_LIMIT_WAIT
        return ClassifiedError(
            error_class=entry.error_class,
            code=entry.code,
            message=safe_message(failure.message),
            retry_after=retry_after,
            ambiguous=entry.error_class is ErrorClass.TRANSIENT and not entry.definite,
        )
