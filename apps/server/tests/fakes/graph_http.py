import ipaddress
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl

import httpx
from pydantic import SecretStr

from motionile.core.clock import FrozenClock
from motionile.core.config import OutboundHttpSettings
from motionile.core.http.safe_client import IPAddress, SafeHttpClient
from motionile.modules.publishing import Platform
from motionile.modules.publishing.providers import ProviderConfig, ProviderDescriptor, UploadHandle
from motionile.modules.publishing.providers.base import ClientCredentials
from motionile.modules.publishing.providers.graph import GraphProvider

PUBLIC_ADDRESS = ipaddress.ip_address("93.184.216.34")
NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
REDIRECT_URI = "https://api.motionile.test/v1/publishing/oauth/test/callback"
CLIENT_ID = "app-id"
CLIENT_SECRET = SecretStr("app-secret-value")
SHORT_LIVED_TOKEN = SecretStr("short-lived-user-token-value")


@dataclass(frozen=True)
class Recorded:
    method: str
    host: str
    path: str
    query: dict[str, str]
    form: dict[str, str]
    headers: dict[str, str]


@dataclass
class Reply:
    status: int = 200
    body: Any = None
    headers: dict[str, str] = field(default_factory=dict[str, str])
    error: Exception | None = None


class GraphScript:
    def __init__(self) -> None:
        self.requests: list[Recorded] = []
        self._routes: dict[tuple[str, str], deque[Reply]] = {}

    def on(
        self, method: str, path: str, body: Any = None, *, status: int = 200, headers: dict[str, str] | None = None
    ) -> None:
        self._routes.setdefault((method.upper(), path), deque()).append(Reply(status, body, headers or {}))

    def fail(self, method: str, path: str, error: Exception) -> None:
        self._routes.setdefault((method.upper(), path), deque()).append(Reply(error=error))

    def sequence(self, method: str, path: str, *bodies: Any) -> None:
        for body in bodies:
            self.on(method, path, body)

    def calls(self, method: str, path: str) -> list[Recorded]:
        return [item for item in self.requests if item.method == method.upper() and item.path == path]

    def handle(self, request: httpx.Request) -> httpx.Response:
        recorded = Recorded(
            method=request.method,
            host=request.headers["host"],
            path=request.url.path,
            query=dict(parse_qsl(request.url.query.decode())),
            form=dict(parse_qsl(request.content.decode())) if request.content else {},
            headers={name.lower(): value for name, value in request.headers.items()},
        )
        self.requests.append(recorded)
        queue = self._routes.get((recorded.method, recorded.path))
        if not queue:
            return httpx.Response(404, json={"error": {"message": "unrouted", "code": 100}})
        reply = queue[0] if len(queue) == 1 else queue.popleft()
        if reply.error is not None:
            raise reply.error
        return httpx.Response(reply.status, json=reply.body, headers=reply.headers)


def make_http(script: GraphScript, descriptor: ProviderDescriptor) -> SafeHttpClient:
    async def resolve(_host: str, _port: int) -> list[IPAddress]:
        return [PUBLIC_ADDRESS]

    return SafeHttpClient(
        OutboundHttpSettings(),
        resolver=resolve,
        allowed_hosts=descriptor.allowed_hosts,
        transport=httpx.MockTransport(script.handle),
    )


class PauseRecorder:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


class SavedHandles:
    def __init__(self) -> None:
        self.saved: list[UploadHandle] = []

    async def save(self, handle: UploadHandle) -> None:
        self.saved.append(handle)


def make_config(platform: Platform, *, api_version: str | None = None) -> ProviderConfig:
    return ProviderConfig(
        platform=platform,
        client=ClientCredentials(CLIENT_ID, CLIENT_SECRET),
        redirect_uri=REDIRECT_URI,
        api_version=api_version,
    )


def build[ProviderT: GraphProvider](
    provider_class: type[ProviderT], script: GraphScript, *, api_version: str | None = None
) -> tuple[ProviderT, PauseRecorder]:
    descriptor = provider_class.descriptor
    provider = provider_class(make_config(descriptor.platform, api_version=api_version), make_http(script, descriptor))
    pause = PauseRecorder()
    provider.pause = pause
    provider.clock = FrozenClock(NOW)
    return provider, pause
