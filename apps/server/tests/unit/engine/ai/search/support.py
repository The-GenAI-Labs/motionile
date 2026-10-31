from collections.abc import Mapping
from dataclasses import dataclass, field

import httpx
import orjson

from motionile.core.http.safe_client import SafeResponse


@dataclass(frozen=True, slots=True)
class RecordedRequest:
    method: str
    url: str
    headers: Mapping[str, str]
    body: Mapping[str, object]


@dataclass(slots=True)
class FakeSearchHttp:
    response: SafeResponse | Exception
    requests: list[RecordedRequest] = field(default_factory=list[RecordedRequest])

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        content: bytes | None = None,
    ) -> SafeResponse:
        body: Mapping[str, object] = orjson.loads(content) if content else {}
        self.requests.append(RecordedRequest(method, url, dict(headers or {}), body))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def json_response(
    payload: object, status: int = 200, headers: Mapping[str, str] | None = None, url: str = "https://api.test/search"
) -> SafeResponse:
    return SafeResponse(status, httpx.Headers(dict(headers or {})), orjson.dumps(payload), url)


def raw_response(content: bytes, status: int = 200) -> SafeResponse:
    return SafeResponse(status, httpx.Headers(), content, "https://api.test/search")
