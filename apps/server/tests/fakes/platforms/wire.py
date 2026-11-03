import ipaddress
import re
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import parse_qsl, urlencode

import httpx
import orjson

from motionile.core.clock import Clock
from motionile.core.config import OutboundHttpSettings
from motionile.core.http.safe_client import IPAddress, SafeHttpClient

PUBLIC_ADDRESS = "93.184.216.34"

type Outcome = Callable[[], httpx.Response | BaseException]


class WorkerKilledError(BaseException):
    pass


@dataclass(frozen=True, slots=True)
class Part:
    name: str | None
    filename: str | None
    content_type: str | None
    data: bytes


@dataclass(frozen=True, slots=True)
class Req:
    method: str
    host: str
    path: str
    query_pairs: tuple[tuple[str, str], ...]
    headers: Mapping[str, str]
    body: bytes
    params: Mapping[str, str] = field(default_factory=dict[str, str])

    @property
    def query(self) -> dict[str, str]:
        return dict(self.query_pairs)

    def query_all(self, name: str) -> list[str]:
        return [value for key, value in self.query_pairs if key == name]

    @property
    def url(self) -> str:
        suffix = f"?{urlencode(self.query_pairs)}" if self.query_pairs else ""
        return f"https://{self.host}{self.path}{suffix}"

    def header(self, name: str) -> str | None:
        return self.headers.get(name.lower())

    def form(self) -> dict[str, str]:
        return dict(parse_qsl(self.body.decode()))

    def json(self) -> Any:
        return orjson.loads(self.body)

    @property
    def bearer(self) -> str | None:
        value = self.headers.get("authorization", "")
        return value.removeprefix("Bearer ") if value.startswith("Bearer ") else None

    def multipart(self) -> list[Part]:
        content_type = self.headers.get("content-type", "")
        return parse_multipart(content_type, self.body)


def parse_multipart(content_type: str, body: bytes) -> list[Part]:
    marker = "boundary="
    if marker not in content_type:
        return []
    boundary = content_type.split(marker, 1)[1].split(";", maxsplit=1)[0].strip().strip('"')
    delimiter = b"--" + boundary.encode()
    parts: list[Part] = []
    for chunk in body.split(delimiter)[1:]:
        if chunk.startswith(b"--"):
            break
        content = chunk.removeprefix(b"\r\n")
        head, _, data = content.partition(b"\r\n\r\n")
        headers: dict[str, str] = {}
        for line in head.decode("utf-8", "replace").split("\r\n"):
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        disposition = headers.get("content-disposition", "")
        parts.append(
            Part(
                name=disposition_value(disposition, "name"),
                filename=disposition_value(disposition, "filename"),
                content_type=headers.get("content-type"),
                data=data.removesuffix(b"\r\n"),
            )
        )
    return parts


def disposition_value(disposition: str, key: str) -> str | None:
    token = f'{key}="'
    if token not in disposition:
        return None
    return disposition.split(token, 1)[1].split('"', 1)[0]


def reply(status: int, payload: object = None, *, headers: Mapping[str, str] | None = None) -> httpx.Response:
    if payload is None:
        return httpx.Response(status, headers=dict(headers or {}))
    return httpx.Response(
        status, content=orjson.dumps(payload), headers={"content-type": "application/json", **(headers or {})}
    )


def respond(status: int, payload: object = None, *, headers: Mapping[str, str] | None = None) -> Outcome:
    def build() -> httpx.Response | BaseException:
        return reply(status, payload, headers=headers)

    return build


def timing_out() -> Outcome:
    def build() -> httpx.Response | BaseException:
        return httpx.ReadTimeout("The platform did not answer in time.")

    return build


def killing_worker() -> Outcome:
    def build() -> httpx.Response | BaseException:
        return WorkerKilledError()

    return build


def instant(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


@dataclass(slots=True)
class Fault:
    outcome: Outcome
    after_effect: bool = False
    skip: int = 0


@dataclass(slots=True)
class Faults:
    queues: dict[str, deque[Fault]] = field(default_factory=dict[str, deque[Fault]])

    def inject(
        self, operation: str, outcome: Outcome, *, after_effect: bool = False, times: int = 1, skip: int = 0
    ) -> None:
        queue = self.queues.setdefault(operation, deque())
        for index in range(times):
            queue.append(Fault(outcome, after_effect, skip if index == 0 else 0))

    def take(self, operation: str) -> Fault | None:
        queue = self.queues.get(operation)
        if not queue:
            return None
        head = queue[0]
        if head.skip > 0:
            head.skip -= 1
            return None
        return queue.popleft()

    def remaining(self, operation: str) -> int:
        return len(self.queues.get(operation, ()))


type Handler = Callable[[Req], httpx.Response]
type Guard = Callable[[str, Callable[[], httpx.Response]], httpx.Response]


@dataclass(slots=True)
class Route:
    method: str
    path: str
    handler: Handler
    host: str | None
    prefix: bool
    operation: str | None
    pattern: re.Pattern[str] | None = field(init=False)

    def __post_init__(self) -> None:
        path = self.path
        pattern = re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[^/]+)", re.escape(path))
        self.pattern = re.compile(f"^{pattern}$") if "{" in path else None

    def match(self, request: Req) -> dict[str, str] | None:
        if self.method != request.method:
            return None
        if self.host is not None and self.host != request.host:
            return None
        if self.pattern is not None:
            found = self.pattern.match(request.path)
            return found.groupdict() if found is not None else None
        matched = request.path.startswith(self.path) if self.prefix else request.path == self.path
        return {} if matched else None


class Router:
    def __init__(self, guard: Guard) -> None:
        self.guard = guard
        self.routes: list[Route] = []

    def add(  # noqa: PLR0913
        self,
        method: str,
        path: str,
        handler: Handler,
        *,
        host: str | None = None,
        prefix: bool = False,
        operation: str | None = None,
    ) -> None:
        self.routes.append(Route(method, path, handler, host, prefix, operation))

    def dispatch(self, request: Req) -> httpx.Response | None:
        for route in self.routes:
            params = route.match(request)
            if params is None:
                continue
            return self.invoke(route, replace(request, params=params))
        return None

    def invoke(self, route: Route, request: Req) -> httpx.Response:
        if route.operation is None:
            return route.handler(request)
        return self.guard(route.operation, lambda: route.handler(request))


class FakePlatform:
    hosts: tuple[str, ...]
    label: ClassVar[str]

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.faults = Faults()
        self.requests: list[Req] = []
        self.router = Router(self.guarded)

    def route(self, request: Req) -> httpx.Response:
        found = self.router.dispatch(request)
        return found if found is not None else self.unrouted(request)

    def handle(self, request: Req) -> httpx.Response:
        self.requests.append(request)
        return self.route(request)

    def guarded(self, operation: str, perform: Callable[[], httpx.Response]) -> httpx.Response:
        fault = self.faults.take(operation)
        if fault is None:
            return perform()
        if fault.after_effect:
            perform()
        outcome = fault.outcome()
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    def calls(self, method: str | None = None, path_prefix: str | None = None) -> list[Req]:
        return [
            item
            for item in self.requests
            if (method is None or item.method == method) and (path_prefix is None or item.path.startswith(path_prefix))
        ]

    def issued_secrets(self) -> list[str]:
        return []

    def unrouted(self, request: Req) -> httpx.Response:
        raise AssertionError(f"{self.label} fake has no route for {request.method} {request.host}{request.path}")


class FakeInternet:
    def __init__(self) -> None:
        self.dns: dict[str, str] = {}
        self.requests: list[Req] = []
        self._hosts: dict[str, FakePlatform] = {}

    def mount[PlatformT: FakePlatform](self, platform: PlatformT) -> PlatformT:
        for host in platform.hosts:
            self._hosts[host.lower()] = platform
        return platform

    def reaches(self, host: str) -> bool:
        return host.lower() in self._hosts

    async def resolve(self, host: str, port: int) -> list[IPAddress]:
        del port
        return [ipaddress.ip_address(self.dns.get(host, PUBLIC_ADDRESS))]

    def handle(self, request: httpx.Request) -> httpx.Response:
        headers = {name.lower(): value for name, value in request.headers.items()}
        host = headers["host"].lower()
        platform = self._hosts.get(host)
        if platform is None:
            raise AssertionError(f"request escaped to an unmounted host: {request.method} {host}{request.url.path}")
        recorded = Req(
            method=request.method,
            host=host,
            path=request.url.path,
            query_pairs=tuple(parse_qsl(request.url.query.decode(), keep_blank_values=True)),
            headers=headers,
            body=request.read(),
        )
        self.requests.append(recorded)
        return platform.handle(recorded)

    def client(self, allowed_hosts: Iterable[str] | None = None) -> SafeHttpClient:
        return SafeHttpClient(
            OutboundHttpSettings(),
            resolver=self.resolve,
            allowed_hosts=allowed_hosts,
            transport=httpx.MockTransport(self.handle),
        )

    def issued_secrets(self) -> list[str]:
        found: list[str] = []
        for platform in {id(item): item for item in self._hosts.values()}.values():
            found.extend(platform.issued_secrets())
        return found
