from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Any, Final, cast

import httpx
import orjson

from motionile.core.http.safe_client import (
    OutboundRequestBlockedError,
    ResponseTooLargeError,
    SafeHttpClient,
    SafeResponse,
)
from motionile.engine.ai.llm.litellm_gateway import FailureKind

type JsonObject = dict[str, Any]

SERVER_ERROR_FLOOR: Final = 500
TRANSIENT_STATUSES: Final = frozenset({HTTPStatus.REQUEST_TIMEOUT, HTTPStatus.TOO_MANY_REQUESTS})
HTTPS_SCHEME: Final = "https"


class MediaHttpError(Exception):
    def __init__(
        self,
        kind: FailureKind,
        reason: str,
        *,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(reason)
        self.kind = kind
        self.reason = reason
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds

    @property
    def rate_limited(self) -> bool:
        return self.status_code == HTTPStatus.TOO_MANY_REQUESTS


def header_seconds(response: SafeResponse, name: str) -> float | None:
    raw = response.headers.get(name)
    if raw is None:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def status_error(response: SafeResponse, provider: str, retry_after_header: str) -> MediaHttpError:
    status = response.status_code
    transient = status in TRANSIENT_STATUSES or status >= SERVER_ERROR_FLOOR
    return MediaHttpError(
        FailureKind.TRANSIENT if transient else FailureKind.PERMANENT,
        f"{provider}_status_{status}",
        status_code=status,
        retry_after_seconds=header_seconds(response, retry_after_header),
    )


def host_matches(url: str, suffixes: Collection[str]) -> bool:
    parsed = httpx.URL(url)
    if parsed.scheme != HTTPS_SCHEME or parsed.userinfo:
        return False
    host = parsed.host.lower()
    return any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in suffixes)


def json_object(response: SafeResponse, provider: str) -> JsonObject:
    try:
        payload: object = orjson.loads(response.content)
    except orjson.JSONDecodeError:
        raise MediaHttpError(FailureKind.PERMANENT, f"{provider}_response_not_json") from None
    if not isinstance(payload, dict):
        raise MediaHttpError(FailureKind.PERMANENT, f"{provider}_response_not_object")
    return cast("JsonObject", payload)


@dataclass(frozen=True, slots=True)
class MediaHttp:
    client: SafeHttpClient = field(repr=False)
    provider: str
    retry_after_header: str = "retry-after"

    async def request(  # noqa: PLR0913
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        json_body: Mapping[str, object] | None = None,
        max_bytes: int | None = None,
        accepted_statuses: Collection[int] = (),
    ) -> SafeResponse:
        request_headers = dict(headers or {})
        content: bytes | None = None
        if json_body is not None:
            content = orjson.dumps(dict(json_body))
            request_headers["Content-Type"] = "application/json"
        try:
            response = await self.client.request(
                method, url, headers=request_headers, content=content, max_bytes=max_bytes
            )
        except httpx.TimeoutException:
            raise MediaHttpError(FailureKind.TIMEOUT, f"{self.provider}_timeout") from None
        except httpx.TransportError:
            raise MediaHttpError(FailureKind.TRANSIENT, f"{self.provider}_unreachable") from None
        except OutboundRequestBlockedError:
            raise MediaHttpError(FailureKind.PERMANENT, f"{self.provider}_blocked_destination") from None
        except ResponseTooLargeError:
            raise MediaHttpError(FailureKind.PERMANENT, f"{self.provider}_response_too_large") from None
        if HTTPStatus.OK <= response.status_code < HTTPStatus.MULTIPLE_CHOICES:
            return response
        if response.status_code in accepted_statuses:
            return response
        raise status_error(response, self.provider, self.retry_after_header)

    async def json(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        json_body: Mapping[str, object] | None = None,
        accepted_statuses: Collection[int] = (),
    ) -> tuple[JsonObject, SafeResponse]:
        response = await self.request(
            method, url, headers=headers, json_body=json_body, accepted_statuses=accepted_statuses
        )
        return json_object(response, self.provider), response
