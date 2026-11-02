import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

FIXTURE_PORT = 8765
ROBOTS = b"User-agent: *\nDisallow: /private/\nAllow: /\n"


@dataclass(frozen=True, slots=True)
class Route:
    status: int
    body: bytes
    content_type: str = "text/html; charset=utf-8"
    location: str | None = None


@dataclass
class FixtureSite:
    routes: dict[str, Route] = field(default_factory=dict[str, Route])
    requests: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    port: int = FIXTURE_PORT

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def serve(self, path: str, body: bytes, content_type: str = "text/html; charset=utf-8", status: int = 200) -> str:
        self.routes[path] = Route(status, body, content_type)
        return self.origin + path

    def redirect(self, path: str, target: str, status: int = 302) -> str:
        self.routes[path] = Route(status, b"", location=target)
        return self.origin + path

    def paths(self) -> list[str]:
        return [path for path, _ in self.requests]

    def agents(self) -> set[str]:
        return {agent for _, agent in self.requests}


def handler_for(site: FixtureSite) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            site.requests.append((self.path, self.headers.get("User-Agent", "")))
            route = site.routes.get(self.path)
            if self.path == "/robots.txt" and route is None:
                route = Route(200, ROBOTS, "text/plain")
            if route is None:
                route = Route(404, b"not found", "text/plain")
            self.send_response(route.status)
            self.send_header("Content-Type", route.content_type)
            self.send_header("Content-Length", str(len(route.body)))
            if route.location is not None:
                self.send_header("Location", route.location)
            self.end_headers()
            self.wfile.write(route.body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            del format, args

    return Handler


@contextmanager
def running_site() -> Generator[FixtureSite]:
    site = FixtureSite()
    server = ThreadingHTTPServer(("127.0.0.1", FIXTURE_PORT), handler_for(site))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield site
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
