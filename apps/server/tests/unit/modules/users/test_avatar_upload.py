from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient

from motionile.core.errors import register_exception_handlers
from motionile.core.ratelimit.policies import HOUR, RateLimitScope, resolve_policies
from motionile.modules.users.avatar_upload import AVATAR_UPLOAD_OPENAPI, UPLOAD_SCHEMA_NAME, read_avatar_upload
from motionile.modules.users.router import users_router

LIMIT = 4096
PNG_HEADER = b"\x89PNG\r\n\x1a\n"


def dependency_calls(dependant: Dependant) -> list[object]:
    calls: list[object] = []
    for sub in dependant.dependencies:
        calls.append(sub.call)
        calls.extend(dependency_calls(sub))
    return calls


def avatar_route() -> APIRoute:
    for route in users_router.routes:
        if isinstance(route, APIRoute) and route.path == "/users/me/avatar" and route.methods == {"PUT"}:
            return route
    raise AssertionError("the avatar upload route is missing")


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    register_exception_handlers(app)

    @app.put("/avatar")
    async def receive(request: Request) -> dict[str, int]:
        return {"bytes": len(await read_avatar_upload(request, LIMIT))}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


def test_the_avatar_route_reads_the_body_itself_instead_of_through_fastapi_file_parameters() -> None:
    route = avatar_route()

    assert route.dependant.body_params == []
    assert route.openapi_extra == AVATAR_UPLOAD_OPENAPI
    schema = AVATAR_UPLOAD_OPENAPI["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert schema == {"$ref": f"#/components/schemas/{UPLOAD_SCHEMA_NAME}"}


def test_the_avatar_route_has_its_own_hourly_rate_limit() -> None:
    names = {getattr(call, "__name__", "") for call in dependency_calls(avatar_route().dependant)}
    policy = resolve_policies({})["users.avatar"]

    assert "rate_limit_users_avatar" in names
    assert [(rule.limit, rule.window_seconds, rule.scope) for rule in policy.rules] == [(10, HOUR, RateLimitScope.USER)]


async def test_a_file_within_the_limit_is_read(client: AsyncClient) -> None:
    response = await client.put("/avatar", files={"file": ("a.png", PNG_HEADER + b"x" * 100, "image/png")})

    assert response.status_code == 200
    assert response.json() == {"bytes": len(PNG_HEADER) + 100}


async def test_a_file_above_the_limit_is_refused_as_avatar_too_large(client: AsyncClient) -> None:
    response = await client.put("/avatar", files={"file": ("a.png", b"x" * (LIMIT + 1), "image/png")})

    assert response.status_code == 413
    assert response.json()["code"] == "avatar_too_large"


async def test_a_declared_body_above_the_form_limit_is_refused_before_it_is_read(client: AsyncClient) -> None:
    response = await client.put(
        "/avatar",
        content=b"x" * 8,
        headers={"content-type": "multipart/form-data; boundary=x", "content-length": str(10 * 1024 * 1024)},
    )

    assert response.status_code == 413
    assert response.json()["code"] == "avatar_too_large"


async def test_extra_parts_missing_files_and_plain_bodies_are_rejected(client: AsyncClient) -> None:
    extra = await client.put("/avatar", files={"file": ("a.png", PNG_HEADER, "image/png")}, data={"note": "x"})
    missing = await client.put("/avatar", data={"other": "x"})
    plain = await client.put("/avatar", content=PNG_HEADER, headers={"content-type": "image/png"})
    text_part = await client.put("/avatar", data={"file": "not a file"})

    assert extra.status_code == 422
    assert missing.status_code == 422
    assert plain.status_code == 422
    assert text_part.status_code == 422


async def chunked(parts: list[bytes]) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


def streamed_form(payload: list[bytes]) -> tuple[list[bytes], dict[str, str]]:
    boundary = "mo-stream"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.png"\r\n'
        "Content-Type: image/png\r\n\r\n"
    ).encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    return [head, *payload, tail], {"content-type": f"multipart/form-data; boundary={boundary}"}


async def test_a_streamed_body_without_a_content_length_is_counted_as_it_arrives(client: AsyncClient) -> None:
    small_parts, headers = streamed_form([PNG_HEADER, b"x" * 100])
    large_parts, _ = streamed_form([PNG_HEADER, *([b"x" * 1024] * 8)])

    small = await client.put("/avatar", content=chunked(small_parts), headers=headers)
    large = await client.put("/avatar", content=chunked(large_parts), headers=headers)

    assert "content-length" not in small.request.headers
    assert small.request.headers.get("transfer-encoding") == "chunked"
    assert small.status_code == 200
    assert small.json() == {"bytes": len(PNG_HEADER) + 100}
    assert large.status_code == 413
    assert large.json()["code"] == "avatar_too_large"
