from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from motionile.core.errors import AppError
from motionile.core.openapi import operation_id
from motionile.core.ratelimit.policies import HOUR, RateLimitScope, resolve_policies
from motionile.core.tasks.registry import TASK_MODULES
from motionile.modules.auth import enforce_csrf
from motionile.modules.knowledge import knowledge_router
from motionile.modules.knowledge.exceptions import UploadTooLargeError
from motionile.modules.knowledge.hooks import export_user_knowledge
from motionile.modules.knowledge.upload import DocumentUpload, read_document_upload
from motionile.modules.users import export_registry, purge_registry

EXPECTED = {
    ("GET", "/knowledge/sources"): ("knowledge_list_sources", 200, False),
    ("POST", "/knowledge/sources/urls"): ("knowledge_add_url_source", 201, True),
    ("POST", "/knowledge/sources/uploads"): ("knowledge_upload_document_source", 201, True),
    ("GET", "/knowledge/sources/{source_id}"): ("knowledge_get_source", 200, False),
    ("GET", "/knowledge/sources/{source_id}/preview"): ("knowledge_preview_source", 200, False),
    ("POST", "/knowledge/sources/{source_id}/refresh"): ("knowledge_refresh_source", 202, True),
    ("DELETE", "/knowledge/sources/{source_id}"): ("knowledge_delete_source", 204, False),
}


def dependency_calls(dependant: Dependant) -> list[object]:
    calls: list[object] = []
    for sub in dependant.dependencies:
        calls.append(sub.call)
        calls.extend(dependency_calls(sub))
    return calls


def routes() -> dict[tuple[str, str], APIRoute]:
    found: dict[tuple[str, str], APIRoute] = {}
    for route in knowledge_router.routes:
        assert isinstance(route, APIRoute)
        assert route.methods is not None
        for method in route.methods:
            found[(method, route.path)] = route
    return found


def test_the_routes_are_exactly_the_documented_set() -> None:
    assert set(routes()) == set(EXPECTED)
    assert knowledge_router.tags == ["knowledge"]


def test_every_route_declares_its_operation_status_response_and_rate_limits() -> None:
    for key, route in routes().items():
        name, status_code, writes = EXPECTED[key]
        names = {getattr(call, "__name__", "") for call in dependency_calls(route.dependant)}
        assert operation_id(route) == name
        assert route.status_code == status_code
        assert route.summary
        assert (route.response_model is None) is (status_code == 204)
        assert enforce_csrf in dependency_calls(route.dependant)
        assert "rate_limit_api_default" in names
        assert ("rate_limit_knowledge_write" in names) is writes, key


def test_the_write_policy_limits_each_user_to_thirty_per_hour() -> None:
    [rule] = resolve_policies({})["knowledge.write"].rules

    assert (rule.limit, rule.window_seconds, rule.scope) == (30, HOUR, RateLimitScope.USER)


def test_the_tasks_and_lifecycle_hooks_are_registered() -> None:
    assert "motionile.modules.knowledge.tasks" in TASK_MODULES
    assert "knowledge" in purge_registry.names()
    with pytest.raises(ValueError, match="already exists"):
        export_registry.register("knowledge", export_user_knowledge)


def test_the_upload_route_documents_a_multipart_body_with_a_file_and_an_optional_title() -> None:
    route = routes()[("POST", "/knowledge/sources/uploads")]
    extra: dict[str, Any] = route.openapi_extra or {}
    body = extra["requestBody"]["content"]["multipart/form-data"]["schema"]["$ref"]

    assert body.endswith("Body_knowledge_upload_document")
    schema = next(value for key, value in extra.items() if key != "requestBody")["Body_knowledge_upload_document"]
    assert set(schema["properties"]) == {"file", "title"}
    assert schema["required"] == ["file"]


def upload_app(limit: int, seen: list[DocumentUpload]) -> FastAPI:
    app = FastAPI()

    @app.exception_handler(AppError)
    async def handle(request: Request, error: AppError) -> JSONResponse:
        del request
        return JSONResponse({"code": error.code}, status_code=error.status_code)

    @app.post("/upload")
    async def upload(request: Request) -> dict[str, int]:
        received = await read_document_upload(request, limit)
        seen.append(received)
        return {"size": len(received.content)}

    return app


async def post(app: FastAPI, **parts: Any) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post("/upload", **parts)


async def test_uploads_are_read_as_a_counted_stream_with_a_filename_derived_title() -> None:
    seen: list[DocumentUpload] = []

    response = await post(upload_app(1_000, seen), files={"file": ("Tide notes.md", b"# Tides\n\nSome text.")})

    assert response.status_code == 200
    assert seen[0].content == b"# Tides\n\nSome text."
    assert seen[0].title == "Tide notes"


async def test_an_explicit_title_wins_over_the_filename() -> None:
    seen: list[DocumentUpload] = []

    await post(upload_app(1_000, seen), files={"file": ("a.txt", b"hello")}, data={"title": "  My notes "})

    assert seen[0].title == "My notes"


@pytest.mark.parametrize("size", [1_001, 5_000])
async def test_an_upload_over_the_limit_is_refused_while_reading(size: int) -> None:
    seen: list[DocumentUpload] = []
    app = upload_app(1_000, seen)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/upload", files={"file": ("a.txt", b"x" * size)})

    assert response.status_code == 413
    assert response.json() == {"code": UploadTooLargeError.default_code}
    assert seen == []


@pytest.mark.parametrize(
    "parts",
    [
        {"data": {"title": "no file"}},
        {"files": {"file": ("a.txt", b"x"), "extra": ("b.txt", b"y")}},
        {"files": {"file": ("a.txt", b"x")}, "data": {"unexpected": "1"}},
        {"files": {"file": ("a.txt", b"x")}, "data": {"title": "t" * 201}},
        {"content": b"not multipart"},
    ],
)
async def test_malformed_upload_bodies_are_rejected_before_anything_is_stored(parts: dict[str, Any]) -> None:
    seen: list[DocumentUpload] = []
    app = upload_app(1_000, seen)

    response = await post(app, **parts)

    assert response.status_code >= 400
    assert seen == []
