import time

import structlog
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from motionile.core.metrics import emit_http_request

logger = structlog.get_logger("motionile.access")
UNMATCHED_ROUTE = "unmatched"
HEALTH_PREFIX = "/health"
EVENT_STREAM = b"text/event-stream"


def route_template(scope: Scope) -> str | None:
    route: object = scope.get("route")
    path: object = getattr(route, "path", None)
    return path if isinstance(path, str) else None


def client_ip(scope: Scope) -> str | None:
    client = Request(scope).client
    return client.host if client is not None else None


def is_event_stream(message: Message) -> bool:
    headers: list[tuple[bytes, bytes]] = message.get("headers", [])
    return any(name.lower() == b"content-type" and value.lower().startswith(EVENT_STREAM) for name, value in headers)


class AccessLogMiddleware:
    def __init__(self, app: ASGIApp, *, enabled: bool = True, service: str = "api") -> None:
        self.app = app
        self.enabled = enabled
        self.service = service

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status_code = 500
        streaming = False

        async def send_capturing_status(message: Message) -> None:
            nonlocal status_code, streaming
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                streaming = is_event_stream(message)
            await send(message)

        try:
            await self.app(scope, receive, send_capturing_status)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            route = route_template(scope) or UNMATCHED_ROUTE
            if not route.startswith(HEALTH_PREFIX):
                emit_http_request(self.service, route, status_code, None if streaming else duration_ms)
            if self.enabled:
                self.log(scope, status_code, duration_ms)

    def log(self, scope: Scope, status_code: int, duration_ms: float) -> None:
        logger.info(
            "http.request",
            method=scope.get("method"),
            path=route_template(scope) or scope.get("path"),
            route=route_template(scope),
            status=status_code,
            duration_ms=duration_ms,
            client_ip=client_ip(scope),
        )
