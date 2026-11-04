import logging
import re
import sys
from collections.abc import Mapping, Sequence
from typing import cast

import orjson
import structlog
from structlog.tracebacks import ExceptionDictTransformer
from structlog.typing import EventDict, Processor, WrappedLogger

from motionile.core.config import Settings

REDACTED = "[REDACTED]"
SENSITIVE_KEYS = frozenset(
    {
        "authorization",
        "proxy_authorization",
        "cookie",
        "cookies",
        "set_cookie",
        "password",
        "token",
        "secret",
        "api_key",
        "otp",
        "otp_code",
        "verification_code",
        "x_csrf_token",
        "x_turnstile_token",
        "idempotency_key",
        "signature",
        "x_razorpay_signature",
        "email",
        "contact",
        "phone",
        "vpa",
        "upi",
        "card",
        "bank",
        "wallet",
        "account_number",
        "ifsc",
        "acquirer_data",
    }
)
QUIET_LOGGERS = (
    "httpx",
    "httpcore",
    "botocore",
    "boto3",
    "urllib3",
    "uvicorn.access",
    "LiteLLM",
    "litellm",
    "langfuse",
)
ACCESS_LOGGER = "uvicorn.access"
CALLBACK_PATH_PATTERN = re.compile(r"^/v1/(?:publishing|auth)/oauth/[^/?#]+/callback$")
ACCESS_TARGET_INDEX = 2
ACCESS_ARGUMENT_COUNT = 5
SENSITIVE_SUFFIXES = ("_token", "_secret", "_password", "_key_id", "_api_key", "_signature")
TOKEN_PATTERNS = (
    re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bya29\.[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b1//[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b(?:EA|IG|TH)[A-Za-z0-9]{40,}"),
    re.compile(r"\bAQ[A-Za-z0-9_-]{50,}"),
    re.compile(r"\b(?:act|rft|clt)\.[A-Za-z0-9._-]{20,}"),
    re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9][A-Za-z0-9_-]{15,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\b(?:access|refresh|id|api)[_-]?(?:token|key)(\"?\s*[:=]\s*\"?)[^\s\",}&]{8,}"),
)


def redact_callback_query(target: str) -> str:
    path, separator, _ = target.partition("?")
    if separator and CALLBACK_PATH_PATTERN.fullmatch(path):
        return f"{path}?{REDACTED}"
    return target


class CallbackQueryFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        arguments = record.args
        if not isinstance(arguments, tuple) or len(arguments) != ACCESS_ARGUMENT_COUNT:
            return True
        target = arguments[ACCESS_TARGET_INDEX]
        if isinstance(target, str):
            record.args = (
                *arguments[:ACCESS_TARGET_INDEX],
                redact_callback_query(target),
                *arguments[ACCESS_TARGET_INDEX + 1 :],
            )
        return True


def normalize_key(key: str) -> str:
    return key.strip().lower().replace("-", "_")


def is_sensitive_key(key: str) -> bool:
    normalized = normalize_key(key)
    return normalized in SENSITIVE_KEYS or normalized.endswith(SENSITIVE_SUFFIXES) or "password" in normalized


def redact(value: object) -> object:
    if isinstance(value, Mapping):
        mapping = cast("Mapping[object, object]", value)
        return {str(key): REDACTED if is_sensitive_key(str(key)) else redact(item) for key, item in mapping.items()}
    if isinstance(value, list | tuple):
        items = cast("Sequence[object]", value)
        return [redact(item) for item in items]
    return value


def scrub_text(value: str) -> str:
    scrubbed = value
    for pattern in TOKEN_PATTERNS:
        scrubbed = pattern.sub(_scrub_match, scrubbed)
    return scrubbed


def _scrub_match(match: re.Match[str]) -> str:
    if match.groups():
        return f"{match.group(0)[: match.start(1) - match.start(0)]}{match.group(1)}{REDACTED}"
    return REDACTED


def scrub_value(value: object) -> object:
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, Mapping):
        mapping = cast("Mapping[object, object]", value)
        return {key: scrub_value(item) for key, item in mapping.items()}
    if isinstance(value, list | tuple):
        items = cast("Sequence[object]", value)
        return [scrub_value(item) for item in items]
    return value


def scrub_secret_values(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    return {key: scrub_value(value) for key, value in event_dict.items()}


def redact_sensitive_fields(_: WrappedLogger, __: str, event_dict: EventDict) -> EventDict:
    return {key: REDACTED if is_sensitive_key(key) else redact(value) for key, value in event_dict.items()}


def _shared_processors() -> list[Processor]:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        redact_sensitive_fields,
        scrub_secret_values,
    ]


def _json_dumps(event: object, **_: object) -> bytes:
    return orjson.dumps(event, default=str)


def configure_logging(settings: Settings) -> None:
    level = logging.getLevelNamesMapping()[settings.logging.level.value]
    logging.basicConfig(level=level, stream=sys.stdout, format="%(message)s", force=True)
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    access = logging.getLogger(ACCESS_LOGGER)
    if not any(isinstance(item, CallbackQueryFilter) for item in access.filters):
        access.addFilter(CallbackQueryFilter())
    if settings.is_local:
        structlog.configure(
            processors=[
                *_shared_processors(),
                structlog.dev.ConsoleRenderer(exception_formatter=structlog.dev.plain_traceback),
            ],
            wrapper_class=structlog.make_filtering_bound_logger(level),
            logger_factory=structlog.PrintLoggerFactory(sys.stdout),
            cache_logger_on_first_use=False,
        )
        return
    structlog.configure(
        processors=[
            *_shared_processors(),
            structlog.processors.ExceptionRenderer(ExceptionDictTransformer(show_locals=False)),
            scrub_secret_values,
            structlog.processors.JSONRenderer(serializer=_json_dumps),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.BytesLoggerFactory(sys.stdout.buffer),
        cache_logger_on_first_use=False,
    )


def bind_request_context(**values: str) -> None:
    structlog.contextvars.bind_contextvars(**values)


def clear_request_context() -> None:
    structlog.contextvars.clear_contextvars()
