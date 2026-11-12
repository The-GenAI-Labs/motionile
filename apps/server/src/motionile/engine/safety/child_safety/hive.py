import base64
import hashlib
import hmac
import re
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Final, Protocol

import httpx
import orjson
import structlog
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError, SafeHttpClient
from motionile.engine.safety.types import (
    ChildSafetyResult,
    ClassifierVerdict,
    HashMatch,
    HashMatchKind,
    HashMatchVerdict,
    ScanContext,
)

logger = structlog.get_logger(__name__)

HIVE_PROVIDER: Final = "hive"
HIVE_HOST: Final = "api.thehive.ai"
HIVE_ASYNC_URL: Final = f"https://{HIVE_HOST}/api/v2/task/async"
HIVE_MEDIA_TYPES: Final = {"image/jpeg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}
HIVE_TEST_HASH_SET: Final = "test"
HIVE_SUCCESS_MESSAGE: Final = "SUCCESS"
HIVE_SUCCESS_CODES: Final = frozenset({"0", "200"})
HIVE_MATCHED_REASON: Final = "matched"
HIVE_CSAM_REASON: Final = "csam"
CALLBACK_CONTEXT: Final = b"motionile.hive-callback.v1\0"
CORRELATION_PATTERN: Final = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
SIGNATURE_PATTERN: Final = re.compile(r"^[A-Za-z0-9_-]{43}$")
TASK_ID_PATTERN: Final = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
CORRELATION_BYTES: Final = 24
SUBMIT_MAX_RESPONSE_BYTES: Final = 64 * 1024
MAX_CALLBACK_BYTES: Final = 256 * 1024
DEFAULT_MAX_UPLOAD_BYTES: Final = 20 * 1024 * 1024
INBOX_GRACE_SECONDS: Final = 60
MATCH_KINDS: Final[dict[str, HashMatchKind]] = {"CSAM": "csam", "SE": "sexual_exploitation"}

type Text64 = Annotated[str, Field(max_length=64)]
type Text128 = Annotated[str, Field(max_length=128)]
type Score = Annotated[float, Field(ge=0.0, le=1.0)]


@dataclass(frozen=True, slots=True)
class HiveConfig:
    api_key: SecretStr
    callback_secret: SecretStr
    callback_base_url: str
    submit_url: str = HIVE_ASYNC_URL
    result_timeout_seconds: float = 60.0
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES
    csam_threshold: float = 0.5
    adult_threshold: float = 0.5
    honour_test_hash_set: bool = False

    def __post_init__(self) -> None:
        if not self.callback_base_url.startswith("https://") or self.callback_base_url.endswith("/"):
            raise ValueError("the Hive callback base URL is an https URL without a trailing slash")
        if not 0.0 < self.csam_threshold <= 1.0 or not 0.0 < self.adult_threshold <= 1.0:
            raise ValueError("Hive classifier thresholds are between 0 (exclusive) and 1")
        if self.result_timeout_seconds <= 0 or self.max_upload_bytes < 1:
            raise ValueError("the Hive timeout and upload limit must be positive")


class HiveResultInbox(Protocol):
    async def expect(self, correlation_id: str, ttl_seconds: int) -> None: ...

    async def receive(self, correlation_id: str, timeout_seconds: float) -> bytes | None: ...

    async def discard(self, correlation_id: str) -> None: ...


class HiveModel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class HiveMatch(HiveModel):
    source_id: str | int | None = Field(default=None, alias="sourceId")
    match_distance: float | None = Field(default=None, alias="matchDistance")


class HiveHashSource(HiveModel):
    hash_set: Text128 = Field(alias="hashSet")
    matches: list[HiveMatch] = Field(default_factory=list[HiveMatch], max_length=100)


class HiveHash(HiveModel):
    hash_type: Text64 = Field(default="unknown", alias="hashType")
    match_types: list[Text64] = Field(default_factory=list[str], alias="matchTypes", max_length=10)
    reasons: list[Text64] = Field(default_factory=list[str], max_length=10)
    sources: list[HiveHashSource] = Field(default_factory=list[HiveHashSource], max_length=100)


class HiveClassifierScores(HiveModel):
    csam: Score
    pornography: Score
    other: Score


class HiveClassifierPrediction(HiveModel):
    csam_classifier: HiveClassifierScores


class HiveFileOutput(HiveModel):
    reasons: list[Text64] = Field(default_factory=list[str], max_length=10)
    classifier_prediction: HiveClassifierPrediction | None = Field(default=None, alias="classifierPrediction")


class HiveOutput(HiveModel):
    file: HiveFileOutput
    hashes: list[HiveHash] = Field(default_factory=list[HiveHash], max_length=100)


class HiveResponse(HiveModel):
    output: HiveOutput


class HiveStatusCode(HiveModel):
    code: str | int
    message: Text128 = ""


class HiveStatus(HiveModel):
    status: HiveStatusCode
    response: HiveResponse | None = None


class HiveCallback(HiveModel):
    id: Text128 | None = None
    metadata: Text128 | None = None
    status: list[HiveStatus] = Field(min_length=1, max_length=10)


class HiveSubmission(HiveModel):
    task_id: Text128 | None = None
    id: Text128 | None = None

    @property
    def reference(self) -> str | None:
        value = self.task_id or self.id
        return value if value is not None and TASK_ID_PATTERN.fullmatch(value) else None


def callback_signature(secret: SecretStr, correlation_id: str) -> str:
    digest = hmac.new(
        secret.get_secret_value().encode("utf-8"), CALLBACK_CONTEXT + correlation_id.encode("ascii"), hashlib.sha256
    ).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def verify_callback_signature(secret: SecretStr, correlation_id: str, signature: str) -> bool:
    if CORRELATION_PATTERN.fullmatch(correlation_id) is None or SIGNATURE_PATTERN.fullmatch(signature) is None:
        return False
    return hmac.compare_digest(callback_signature(secret, correlation_id), signature)


def callback_url(config: HiveConfig, correlation_id: str) -> str:
    return f"{config.callback_base_url}/{correlation_id}/{callback_signature(config.callback_secret, correlation_id)}"


def new_correlation_id() -> str:
    return secrets.token_urlsafe(CORRELATION_BYTES)


def multipart_body(
    boundary: str, fields: Sequence[tuple[str, str]], *, filename: str, media_type: str, data: bytes
) -> bytes:
    parts: list[bytes] = []
    for name, value in fields:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="media"; filename="{filename}"\r\n'
            f"Content-Type: {media_type}\r\n\r\n"
        ).encode()
    )
    parts.append(data)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts)


def match_kind(match_types: Sequence[str]) -> HashMatchKind:
    kinds = {MATCH_KINDS.get(value.upper(), "other") for value in match_types}
    if "csam" in kinds:
        return "csam"
    if "sexual_exploitation" in kinds:
        return "sexual_exploitation"
    return "other"


def counted_matches(output: HiveOutput, *, honour_test_hash_set: bool) -> tuple[HashMatch, ...]:
    found: list[HashMatch] = []
    for entry in output.hashes:
        if not entry.match_types and HIVE_MATCHED_REASON not in entry.reasons:
            continue
        for source in entry.sources:
            if source.hash_set == HIVE_TEST_HASH_SET and not honour_test_hash_set:
                continue
            for match in source.matches or [HiveMatch()]:
                found.append(
                    HashMatch(
                        hash_type=entry.hash_type,
                        hash_set=source.hash_set,
                        match_kind=match_kind(entry.match_types),
                        distance=match.match_distance,
                        source_reference=str(match.source_id)[:128] if match.source_id is not None else "unknown",
                    )
                )
    return tuple(found)


def classify(file: HiveFileOutput, config: HiveConfig) -> tuple[ClassifierVerdict, float | None, float | None]:
    prediction = file.classifier_prediction
    if prediction is None:
        if HIVE_CSAM_REASON in file.reasons:
            return ClassifierVerdict.SUSPECTED_CSAM, None, None
        return ClassifierVerdict.UNSCORABLE, None, None
    scores = prediction.csam_classifier
    if HIVE_CSAM_REASON in file.reasons or scores.csam >= config.csam_threshold:
        verdict = ClassifierVerdict.SUSPECTED_CSAM
    elif scores.pornography >= config.adult_threshold:
        verdict = ClassifierVerdict.ADULT
    else:
        verdict = ClassifierVerdict.BENIGN
    return verdict, scores.csam, scores.pornography


def is_success(status: HiveStatusCode) -> bool:
    return str(status.code) in HIVE_SUCCESS_CODES and status.message.upper() == HIVE_SUCCESS_MESSAGE


def parse_callback(  # noqa: PLR0913
    body: bytes,
    *,
    config: HiveConfig,
    correlation_id: str,
    task_id: str | None,
    media_sha256: str,
    checked_at: datetime,
) -> ChildSafetyResult:
    unavailable = ChildSafetyResult.unavailable(HIVE_PROVIDER, media_sha256, checked_at)
    if len(body) > MAX_CALLBACK_BYTES:
        return unavailable
    try:
        callback = HiveCallback.model_validate(orjson.loads(body))
    except (orjson.JSONDecodeError, ValidationError):
        return unavailable
    if callback.metadata is not None and callback.metadata != correlation_id:
        return unavailable
    if task_id is not None and callback.id is not None and callback.id != task_id:
        return unavailable
    first = callback.status[0]
    if not is_success(first.status) or first.response is None:
        return unavailable
    output = first.response.output
    matches = counted_matches(output, honour_test_hash_set=config.honour_test_hash_set)
    if matches:
        verdict, csam, adult = ClassifierVerdict.UNSCORABLE, None, None
    else:
        verdict, csam, adult = classify(output.file, config)
    return ChildSafetyResult(
        provider=HIVE_PROVIDER,
        provider_request_id=task_id or callback.id,
        media_sha256=media_sha256,
        hash_verdict=HashMatchVerdict.MATCH if matches else HashMatchVerdict.NO_MATCH,
        matches=matches,
        classifier_verdict=verdict,
        csam_score=csam,
        adult_score=adult,
        checked_at=checked_at,
    )


def system_now() -> datetime:
    return datetime.now(UTC)


class HiveCsamScanner:
    def __init__(
        self,
        config: HiveConfig,
        http: SafeHttpClient,
        inbox: HiveResultInbox,
        *,
        now: Callable[[], datetime] = system_now,
        correlation_ids: Callable[[], str] = new_correlation_id,
    ) -> None:
        self._config = config
        self._http = http
        self._inbox = inbox
        self._now = now
        self._correlation_ids = correlation_ids

    @property
    def name(self) -> str:
        return HIVE_PROVIDER

    async def scan_image(self, data: bytes, media_type: str, context: ScanContext) -> ChildSafetyResult:
        media_sha256 = hashlib.sha256(data).hexdigest()
        extension = HIVE_MEDIA_TYPES.get(media_type)
        if extension is None or not data or len(data) > self._config.max_upload_bytes:
            logger.warning("safety.hive_media_refused", subject_type=context.subject_type.value, size=len(data))
            return ChildSafetyResult.unavailable(HIVE_PROVIDER, media_sha256, self._now())
        correlation_id = self._correlation_ids()
        try:
            return await self._scan(data, media_type, extension, correlation_id, media_sha256)
        except Exception as error:
            logger.warning(
                "safety.hive_unavailable", subject_type=context.subject_type.value, error=type(error).__name__
            )
            return ChildSafetyResult.unavailable(HIVE_PROVIDER, media_sha256, self._now())
        finally:
            await self._discard(correlation_id)

    async def _scan(
        self, data: bytes, media_type: str, extension: str, correlation_id: str, media_sha256: str
    ) -> ChildSafetyResult:
        timeout = self._config.result_timeout_seconds
        await self._inbox.expect(correlation_id, int(timeout) + INBOX_GRACE_SECONDS)
        task_id = await self._submit(data, media_type, extension, correlation_id)
        if task_id is None:
            return ChildSafetyResult.unavailable(HIVE_PROVIDER, media_sha256, self._now())
        body = await self._inbox.receive(correlation_id, timeout)
        if body is None:
            logger.warning("safety.hive_callback_timeout", task_id=task_id)
            return ChildSafetyResult.unavailable(HIVE_PROVIDER, media_sha256, self._now())
        return parse_callback(
            body,
            config=self._config,
            correlation_id=correlation_id,
            task_id=task_id,
            media_sha256=media_sha256,
            checked_at=self._now(),
        )

    async def _submit(self, data: bytes, media_type: str, extension: str, correlation_id: str) -> str | None:
        boundary = secrets.token_hex(16)
        body = multipart_body(
            boundary,
            (("callback_url", callback_url(self._config, correlation_id)), ("metadata", correlation_id)),
            filename=f"upload.{extension}",
            media_type=media_type,
            data=data,
        )
        try:
            response = await self._http.request(
                "POST",
                self._config.submit_url,
                headers={
                    "Authorization": f"Token {self._config.api_key.get_secret_value()}",
                    "Accept": "application/json",
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                },
                content=body,
                max_bytes=SUBMIT_MAX_RESPONSE_BYTES,
            )
        except (OutboundRequestBlockedError, ResponseTooLargeError, httpx.HTTPError) as error:
            logger.warning("safety.hive_submit_failed", error=type(error).__name__)
            return None
        if not httpx.codes.is_success(response.status_code):
            logger.warning("safety.hive_submit_rejected", status=response.status_code)
            return None
        try:
            submission = HiveSubmission.model_validate(response.json())
        except (orjson.JSONDecodeError, ValidationError):
            return None
        return submission.reference

    async def _discard(self, correlation_id: str) -> None:
        try:
            await self._inbox.discard(correlation_id)
        except Exception as error:
            logger.warning("safety.hive_inbox_discard_failed", error=type(error).__name__)
