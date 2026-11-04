import ipaddress
import json
from collections import deque
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx

from motionile.core.config import OutboundHttpSettings
from motionile.core.http.safe_client import IPAddress, SafeHttpClient
from motionile.modules.publishing.providers import UploadHandle

PUBLIC_ADDRESS = ipaddress.ip_address("93.184.216.34")

type Reply = httpx.Response | Exception | Callable[[RecordedRequest], httpx.Response]


@dataclass(frozen=True, slots=True)
class RecordedRequest:
    method: str
    url: str
    headers: dict[str, str]
    body: bytes

    @property
    def path(self) -> str:
        parts = urlsplit(self.url)
        return f"{parts.scheme}://{parts.netloc}{parts.path}"

    @property
    def query(self) -> dict[str, str]:
        return dict(parse_qsl(urlsplit(self.url).query))

    @property
    def form(self) -> dict[str, str]:
        return dict(parse_qsl(self.body.decode()))

    def json(self) -> Any:
        return json.loads(self.body)


@dataclass(slots=True)
class Route:
    method: str
    prefix: str
    replies: deque[Reply] = field(default_factory=deque[Reply])


def json_reply(status: int, body: Any, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=body, headers=headers)


def empty_reply(status: int, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, headers=headers)


class FakeGoogle:
    def __init__(self) -> None:
        self.requests: list[RecordedRequest] = []
        self._routes: list[Route] = []

    def on(self, method: str, prefix: str, *replies: Reply) -> None:
        self._routes.append(Route(method, prefix, deque(replies)))

    def calls(self, method: str | None = None, prefix: str | None = None) -> list[RecordedRequest]:
        return [
            request
            for request in self.requests
            if (method is None or request.method == method) and (prefix is None or request.url.startswith(prefix))
        ]

    def handle(self, request: httpx.Request) -> httpx.Response:
        headers = {name.lower(): value for name, value in request.headers.items()}
        recorded = RecordedRequest(
            request.method,
            f"https://{headers['host']}{request.url.raw_path.decode()}",
            headers,
            request.read(),
        )
        self.requests.append(recorded)
        for route in self._routes:
            if route.method == recorded.method and recorded.url.startswith(route.prefix):
                reply = route.replies[0] if len(route.replies) == 1 else route.replies.popleft()
                if isinstance(reply, Exception):
                    raise reply
                if isinstance(reply, httpx.Response):
                    return reply
                return reply(recorded)
        raise AssertionError(f"unexpected HTTP call {recorded.method} {recorded.url}")

    def client(self, allowed_hosts: tuple[str, ...]) -> SafeHttpClient:
        async def resolve(_host: str, _port: int) -> list[IPAddress]:
            return [PUBLIC_ADDRESS]

        return SafeHttpClient(
            OutboundHttpSettings(),
            resolver=resolve,
            allowed_hosts=allowed_hosts,
            transport=httpx.MockTransport(self.handle),
        )


class MemoryStream:
    def __init__(self, data: bytes, piece: int = 100_000) -> None:
        self.data = data
        self.piece = piece
        self.offsets: list[int] = []

    async def open(self, offset: int = 0) -> AsyncGenerator[bytes]:
        self.offsets.append(offset)
        for start in range(offset, len(self.data), self.piece):
            yield self.data[start : start + self.piece]


class RecordingSink:
    def __init__(self) -> None:
        self.saved: list[UploadHandle] = []

    async def save(self, handle: UploadHandle) -> None:
        self.saved.append(handle)
