import ipaddress
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl

import httpx
import orjson

from motionile.core.config import OutboundHttpSettings
from motionile.core.http.safe_client import IPAddress, SafeHttpClient

PUBLIC_ADDRESS = "93.184.216.34"


@dataclass(frozen=True, slots=True)
class Call:
    method: str
    host: str
    path: str
    query: Mapping[str, str]
    headers: Mapping[str, str]
    body: bytes

    @property
    def url(self) -> str:
        return f"https://{self.host}{self.path}"

    def json(self) -> Any:
        return orjson.loads(self.body)


type Responder = Callable[[Call], httpx.Response | Exception]


def json_response(status: int, payload: object, headers: Mapping[str, str] | None = None) -> httpx.Response:
    return httpx.Response(
        status, content=orjson.dumps(payload), headers={"content-type": "application/json", **(headers or {})}
    )


class BlogServer:
    def __init__(
        self,
        responder: Responder,
        *,
        allowed_hosts: tuple[str, ...] | None = None,
        dns: Mapping[str, str] | None = None,
    ) -> None:
        self.responder = responder
        self.dns = dict(dns or {})
        self.calls: list[Call] = []
        self.client = SafeHttpClient(
            OutboundHttpSettings(),
            resolver=self._resolve,
            allowed_hosts=allowed_hosts,
            transport=httpx.MockTransport(self._handle),
        )

    async def _resolve(self, host: str, _port: int) -> list[IPAddress]:
        return [ipaddress.ip_address(self.dns.get(host, PUBLIC_ADDRESS))]

    def _handle(self, request: httpx.Request) -> httpx.Response:
        call = Call(
            method=request.method,
            host=request.headers["host"],
            path=request.url.path,
            query=dict(parse_qsl(request.url.query.decode())),
            headers={name.lower(): value for name, value in request.headers.items()},
            body=request.read(),
        )
        self.calls.append(call)
        outcome = self.responder(call)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def made(self, method: str, path: str | None = None) -> list[Call]:
        return [call for call in self.calls if call.method == method and (path is None or call.path == path)]


@dataclass(slots=True)
class Routes:
    table: dict[tuple[str, str], list[httpx.Response | Exception]] = field(
        default_factory=dict[tuple[str, str], list[httpx.Response | Exception]]
    )

    def on(self, method: str, path: str, *outcomes: httpx.Response | Exception) -> "Routes":
        self.table.setdefault((method, path), []).extend(outcomes)
        return self

    def __call__(self, call: Call) -> httpx.Response | Exception:
        queued = self.table.get((call.method, call.path))
        if not queued:
            raise AssertionError(f"unexpected call {call.method} {call.host}{call.path}")
        return queued.pop(0) if len(queued) > 1 else queued[0]
