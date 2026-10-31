from collections.abc import Mapping
from http import HTTPStatus
from typing import Any, Final, cast

import httpx
import orjson

from motionile.core.http.safe_client import OutboundRequestBlockedError, ResponseTooLargeError, SafeResponse
from motionile.engine.ai.search.errors import SearchRateLimited, SearchUnavailable
from motionile.engine.ai.search.models import SearchHttp

SERVER_ERROR_FLOOR: Final = 500
QUOTA_STATUSES: Final = frozenset({432, 433})
TIMEOUT_STATUSES: Final = frozenset({HTTPStatus.REQUEST_TIMEOUT, HTTPStatus.GATEWAY_TIMEOUT})


def retry_after(response: SafeResponse) -> float | None:
    raw = response.headers.get("retry-after")
    if raw is None:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        return None
    return seconds if seconds >= 0 else None


def raise_for_status(response: SafeResponse) -> None:
    status = response.status_code
    if HTTPStatus.OK <= status < HTTPStatus.MULTIPLE_CHOICES:
        return
    if status == HTTPStatus.TOO_MANY_REQUESTS:
        raise SearchRateLimited("rate_limited", retry_after_seconds=retry_after(response))
    if status in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
        raise SearchUnavailable("unauthorized")
    if status in QUOTA_STATUSES:
        raise SearchUnavailable("quota_exhausted")
    if status in TIMEOUT_STATUSES:
        raise SearchUnavailable("timeout")
    if status >= SERVER_ERROR_FLOOR:
        raise SearchUnavailable("server_error")
    raise SearchUnavailable("rejected")


async def post_json(
    http: SearchHttp, url: str, headers: Mapping[str, str], body: Mapping[str, object]
) -> Mapping[str, object]:
    request_headers = {**headers, "Content-Type": "application/json", "Accept": "application/json"}
    try:
        response = await http.request("POST", url, headers=request_headers, content=orjson.dumps(dict(body)))
    except httpx.TimeoutException:
        raise SearchUnavailable("timeout") from None
    except httpx.TransportError:
        raise SearchUnavailable("unreachable") from None
    except OutboundRequestBlockedError:
        raise SearchUnavailable("endpoint_blocked") from None
    except ResponseTooLargeError:
        raise SearchUnavailable("response_too_large") from None
    raise_for_status(response)
    try:
        payload: object = response.json()
    except ValueError:
        raise SearchUnavailable("invalid_response") from None
    if not isinstance(payload, dict):
        raise SearchUnavailable("invalid_response")
    return cast("Mapping[str, Any]", payload)
