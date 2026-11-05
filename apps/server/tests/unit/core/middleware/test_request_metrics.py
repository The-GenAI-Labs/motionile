from collections.abc import AsyncIterator, Iterator
from typing import Any

import orjson
import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from httpx import ASGITransport, AsyncClient

from motionile.core import metrics
from motionile.core.config import ObservabilitySettings, Settings
from motionile.core.metrics import configure_metrics
from motionile.core.middleware.access_log import AccessLogMiddleware


@pytest.fixture
def lines() -> Iterator[list[dict[str, Any]]]:
    captured: list[dict[str, Any]] = []
    previous = (metrics.emitter.namespace, metrics.emitter.enabled, metrics.emitter.writer)
    configure_metrics(
        Settings(observability=ObservabilitySettings(metrics_emf_enabled=True)),
        writer=lambda line: captured.append(orjson.loads(line)),
    )
    yield captured
    metrics.emitter.namespace, metrics.emitter.enabled, metrics.emitter.writer = previous


def build_app() -> FastAPI:
    app = FastAPI()

    @app.get("/items/{item_id}")
    async def read_item(item_id: int) -> dict[str, int]:
        return {"item": item_id}

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/stream")
    async def stream() -> StreamingResponse:
        async def events() -> AsyncIterator[bytes]:
            yield b"data: 1\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    app.add_middleware(AccessLogMiddleware, enabled=False, service="mcp")
    return app


async def test_requests_emit_route_templates_even_when_the_access_log_is_off(lines: list[dict[str, Any]]) -> None:
    async with AsyncClient(transport=ASGITransport(app=build_app()), base_url="http://test") as http:
        await http.get("/items/7")
        await http.get("/missing/path")

    found, missing = lines
    assert (found["Service"], found["route"], found["status"], found["ServerErrors"]) == (
        "mcp",
        "/items/{item_id}",
        200,
        0,
    )
    assert found["RequestLatency"] >= 0
    assert (missing["route"], missing["status"]) == ("unmatched", 404)


async def test_health_checks_are_not_counted_and_streams_have_no_latency(lines: list[dict[str, Any]]) -> None:
    async with AsyncClient(transport=ASGITransport(app=build_app()), base_url="http://test") as http:
        await http.get("/health/live")
        await http.get("/stream")

    [stream] = lines
    assert stream["route"] == "/stream"
    assert "RequestLatency" not in stream
