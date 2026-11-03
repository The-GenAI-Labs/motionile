from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

import httpx

from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError, SafeResponse
from motionile.core.logging import scrub_text

MAX_MESSAGE_CHARS = 300
MAX_RETRY_AFTER = timedelta(hours=24)
DEFAULT_RATE_LIMIT_WAIT = timedelta(minutes=15)
HTTP_UNAUTHORIZED = 401
HTTP_TOO_MANY_REQUESTS = 429
HTTP_SERVER_ERROR = 500
TRANSIENT_STATUSES = frozenset({408, 425})
VALIDATION_STATUSES = frozenset({400, 413, 414, 415, 422})


class Stage(StrEnum):
    CONNECT = "connect"
    REFRESH = "refresh"
    VALIDATE = "validate"
    LIMITS = "limits"
    PREPARE = "prepare"
    UPLOAD = "upload"
    PUBLISH = "publish"
    FETCH_STATUS = "fetch_status"
    REVOKE = "revoke"


class ErrorClass(StrEnum):
    AUTH = "auth"
    RATE_LIMITED = "rate_limited"
    VALIDATION = "validation"
    TRANSIENT = "transient"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class ClassifiedError:
    error_class: ErrorClass
    code: str
    message: str
    retry_after: timedelta | None = None
    ambiguous: bool = False


class ProviderCallError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        platform_code: str | None = None,
        retry_after: timedelta | None = None,
        transport: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.platform_code = platform_code
        self.retry_after = retry_after
        self.transport = transport


class ProviderRejectedError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class ErrorRule:
    error_class: ErrorClass
    code: str
    status_codes: frozenset[int] = frozenset()
    platform_codes: frozenset[str] = frozenset()

    def matches(self, failure: ProviderCallError) -> bool:
        if self.platform_codes and failure.platform_code not in self.platform_codes:
            return False
        if self.status_codes and failure.status_code not in self.status_codes:
            return False
        return bool(self.platform_codes or self.status_codes)


def safe_message(message: str) -> str:
    collapsed = " ".join(scrub_text(message).split())
    return collapsed[:MAX_MESSAGE_CHARS]


def safe_detail(value: str | None) -> str | None:
    if value is None:
        return None
    return safe_message(value) or None


def parse_retry_after(headers: Mapping[str, str]) -> timedelta | None:
    value = headers.get("retry-after")
    if value is None or not value.strip().isdigit():
        return None
    return min(timedelta(seconds=int(value.strip())), MAX_RETRY_AFTER)


def failure_from_response(
    response: SafeResponse, *, platform_code: str | None = None, message: str | None = None
) -> ProviderCallError:
    return ProviderCallError(
        message or f"The platform answered with status {response.status_code}.",
        status_code=response.status_code,
        platform_code=platform_code,
        retry_after=parse_retry_after({name.lower(): value for name, value in response.headers.items()}),
    )


def classify_status(status_code: int) -> ErrorClass:
    if status_code == HTTP_UNAUTHORIZED:
        return ErrorClass.AUTH
    if status_code == HTTP_TOO_MANY_REQUESTS:
        return ErrorClass.RATE_LIMITED
    if status_code in TRANSIENT_STATUSES or status_code >= HTTP_SERVER_ERROR:
        return ErrorClass.TRANSIENT
    if status_code in VALIDATION_STATUSES:
        return ErrorClass.VALIDATION
    return ErrorClass.REJECTED


def build_classified(error_class: ErrorClass, code: str, failure: ProviderCallError) -> ClassifiedError:
    retry_after = failure.retry_after
    if error_class is ErrorClass.RATE_LIMITED:
        retry_after = retry_after or DEFAULT_RATE_LIMIT_WAIT
    return ClassifiedError(
        error_class=error_class,
        code=code,
        message=safe_message(failure.message),
        retry_after=retry_after,
        ambiguous=error_class is ErrorClass.TRANSIENT,
    )


def classify_transport(error: Exception) -> ClassifiedError | None:
    if isinstance(error, httpx.TimeoutException | TimeoutError):
        return ClassifiedError(
            ErrorClass.TRANSIENT, "platform_timeout", "The platform did not answer in time.", ambiguous=True
        )
    if isinstance(error, httpx.TransportError | ConnectionError):
        return ClassifiedError(
            ErrorClass.TRANSIENT, "platform_unreachable", "The platform could not be reached.", ambiguous=True
        )
    if isinstance(error, OutboundRequestBlockedError):
        return ClassifiedError(
            ErrorClass.REJECTED, "outbound_blocked", "The request to the platform was blocked by Motionile."
        )
    if isinstance(error, ResponseTooLargeError):
        return ClassifiedError(ErrorClass.REJECTED, "response_too_large", "The platform answer was too large.")
    return None


class ErrorClassification:
    def __init__(self, rules: Sequence[ErrorRule] = ()) -> None:
        self._rules = tuple(rules)

    def classify(self, error: Exception) -> ClassifiedError:
        if isinstance(error, ProviderRejectedError):
            return ClassifiedError(ErrorClass.REJECTED, error.code, safe_message(error.message))
        if isinstance(error, ProviderCallError):
            return self._classify_failure(error)
        transport = classify_transport(error)
        if transport is not None:
            return transport
        return ClassifiedError(ErrorClass.TRANSIENT, "unexpected_error", "The publishing step failed unexpectedly.")

    def _classify_failure(self, failure: ProviderCallError) -> ClassifiedError:
        if failure.transport:
            return ClassifiedError(
                ErrorClass.TRANSIENT, "platform_unreachable", safe_message(failure.message), ambiguous=True
            )
        for rule in self._rules:
            if rule.matches(failure):
                return build_classified(rule.error_class, rule.code, failure)
        if failure.status_code is None:
            return build_classified(ErrorClass.TRANSIENT, "platform_error", failure)
        error_class = classify_status(failure.status_code)
        return build_classified(error_class, f"platform_{error_class.value}", failure)
