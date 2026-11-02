from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta

from motionile.core.http.safe_client import SafeResponse
from motionile.core.logging import scrub_text
from motionile.modules.publishing.providers.base import JsonValue, StatusQuery
from motionile.modules.publishing.providers.errors import (
    ErrorClass,
    ErrorRule,
    ProviderCallError,
    failure_from_response,
)

type JsonObject = dict[str, JsonValue]

UNREADABLE_CODE = "response_unreadable"
INVALID_ARTICLE_CODE = "article_invalid"
UNREADABLE_RULE = ErrorRule(
    ErrorClass.TRANSIENT, "platform_response_unreadable", platform_codes=frozenset({UNREADABLE_CODE})
)
REDACTED = "[redacted]"
MAX_REMOTE_MESSAGE_CHARS = 300
HTTP_BAD_REQUEST = 400
SUCCESS_STATUSES = range(200, 300)
WINDOW_SKEW = timedelta(minutes=2)


def redact(text: str, secrets: Iterable[str]) -> str:
    cleaned = text
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, REDACTED)
    return cleaned


def is_success(response: SafeResponse) -> bool:
    return response.status_code in SUCCESS_STATUSES


def as_object(value: JsonValue) -> JsonObject | None:
    return value if isinstance(value, dict) else None


def as_list(value: JsonValue) -> list[JsonValue]:
    return value if isinstance(value, list) else []


def get_str(source: Mapping[str, JsonValue], key: str) -> str | None:
    value = source.get(key)
    return value if isinstance(value, str) and value else None


def get_int(source: Mapping[str, JsonValue], key: str) -> int | None:
    value = source.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def get_object(source: Mapping[str, JsonValue], key: str) -> JsonObject | None:
    return as_object(source.get(key))


def get_list(source: Mapping[str, JsonValue], key: str) -> list[JsonValue]:
    return as_list(source.get(key))


def get_identifier(source: Mapping[str, JsonValue], key: str) -> str | None:
    value = source.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return str(value)
    return value if isinstance(value, str) and value else None


def parse_body(response: SafeResponse) -> JsonValue | None:
    if not response.content:
        return None
    try:
        value: JsonValue = response.json()
    except ValueError:
        return None
    return value


def body_object(response: SafeResponse) -> JsonObject:
    body = parse_body(response)
    return (as_object(body) if body is not None else None) or {}


def read_json(response: SafeResponse) -> JsonValue:
    value = parse_body(response)
    if value is None:
        raise ProviderCallError(
            "The platform answer could not be read.",
            status_code=response.status_code,
            platform_code=UNREADABLE_CODE,
        )
    return value


def read_object(response: SafeResponse) -> JsonObject:
    value = as_object(read_json(response))
    if value is None:
        raise ProviderCallError(
            "The platform answer had an unexpected shape.",
            status_code=response.status_code,
            platform_code=UNREADABLE_CODE,
        )
    return value


def failure(
    response: SafeResponse,
    secrets: Iterable[str],
    *,
    message: str | None = None,
    platform_code: str | None = None,
) -> ProviderCallError:
    cleaned = " ".join(scrub_text(redact(message, secrets)).split())[:MAX_REMOTE_MESSAGE_CHARS] if message else None
    return failure_from_response(response, platform_code=platform_code, message=cleaned or None)


def invalid_article(message: str) -> ProviderCallError:
    return ProviderCallError(message, status_code=HTTP_BAD_REQUEST, platform_code=INVALID_ARTICLE_CODE)


def parse_instant(value: str | None, *, assume_utc: bool = True) -> datetime | None:
    if value is None:
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = f"{text[:-1]}+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        if not assume_utc:
            return None
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def in_window(moment: datetime | None, query: StatusQuery) -> bool:
    if moment is None:
        return False
    return query.window_start - WINDOW_SKEW <= moment <= query.window_end + WINDOW_SKEW
