import ipaddress
import json
from collections import deque
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

import httpx
from pydantic import SecretStr

from motionile.core.clock import FrozenClock
from motionile.core.config import OutboundHttpSettings
from motionile.core.http.safe_client import IPAddress, SafeHttpClient
from motionile.modules.publishing.providers import (
    AccountContext,
    ClientCredentials,
    ProviderConfig,
    TokenSet,
    UploadHandle,
)

PUBLIC_ADDRESS = ipaddress.ip_address("93.184.216.34")
NOW = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)
ACCOUNT_ID = UUID("01939a5e-0000-7000-8000-0000000000a1")
TARGET_ID = UUID("01939a5e-0000-7000-8000-0000000000e1")
REDIRECT_URI = "https://api.motionile.test/v1/publishing/oauth/callback"
ACCESS_VALUE = "access-token-value-1234567890"
REFRESH_VALUE = "refresh-token-value-1234567890"
CLIENT_VALUE = "client-secret-value-1234567890"

type Reply = httpx.Response | Exception | Callable[[RecordedRequest], httpx.Response]


@dataclass(frozen=True, slots=True)
class RecordedRequest:
    method: str
    url: str
    headers: dict[str, str]
    body: bytes

    @property
    def host(self) -> str:
        return urlsplit(self.url).hostname or ""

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


class FakeHttp:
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
    def __init__(self, data: bytes, piece: int = 65_536) -> None:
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


class Sleeps:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


def fixed_clock() -> FrozenClock:
    return FrozenClock(NOW)


def config_for_tests(platform_value: Any, *, audited: bool = False, api_version: str | None = None) -> ProviderConfig:
    return ProviderConfig(
        platform=platform_value,
        client=ClientCredentials("client-id-1", SecretStr(CLIENT_VALUE)),
        redirect_uri=REDIRECT_URI,
        api_version=api_version,
        audited=audited,
    )


def context_for_tests(
    external_account_id: str,
    *,
    account_type: str | None = None,
    handle: str | None = None,
    scopes: tuple[str, ...] = (),
    refresh_value: str | None = None,
) -> AccountContext:
    return AccountContext(
        account_id=ACCOUNT_ID,
        external_account_id=external_account_id,
        tokens=TokenSet(
            access_token=SecretStr(ACCESS_VALUE),
            refresh_token=SecretStr(refresh_value) if refresh_value else None,
            expires_at=NOW,
            scopes=scopes,
        ),
        account_type=account_type,
        handle=handle,
        scopes=scopes,
    )
