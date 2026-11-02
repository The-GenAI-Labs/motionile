from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from fastapi import FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from tests.unit.modules.memory.support import OTHER, USER, Harness, build_harness

from motionile.core.dependencies import get_cursor_codec
from motionile.core.errors import register_exception_handlers
from motionile.core.openapi import operation_id
from motionile.core.pagination import CursorCodec
from motionile.modules.auth import enforce_csrf
from motionile.modules.memory import memory_router
from motionile.modules.memory.dependencies import get_current_user_id, get_memory_service

EXPECTED = {
    ("GET", "/memory"): ("memory_list_memories", 200, False),
    ("POST", "/memory"): ("memory_create_memory", 201, True),
    ("DELETE", "/memory"): ("memory_clear_memories", 200, True),
    ("GET", "/memory/summary"): ("memory_get_memory_summary", 200, False),
    ("GET", "/memory/{memory_id}"): ("memory_get_memory", 200, False),
    ("PATCH", "/memory/{memory_id}"): ("memory_update_memory", 200, True),
    ("DELETE", "/memory/{memory_id}"): ("memory_delete_memory", 204, True),
    ("POST", "/memory/{memory_id}/approve"): ("memory_approve_memory", 200, True),
    ("POST", "/memory/{memory_id}/reject"): ("memory_reject_memory", 200, True),
}
USER_HEADER = "x-test-user"


def dependency_calls(dependant: Dependant) -> list[object]:
    calls: list[object] = []
    for sub in dependant.dependencies:
        calls.append(sub.call)
        calls.extend(dependency_calls(sub))
    return calls


def routes() -> dict[tuple[str, str], APIRoute]:
    found: dict[tuple[str, str], APIRoute] = {}
    for route in memory_router.routes:
        assert isinstance(route, APIRoute)
        assert route.methods is not None
        for method in route.methods:
            found[(method, route.path)] = route
    return found


def test_the_routes_are_exactly_the_documented_set() -> None:
    assert set(routes()) == set(EXPECTED)
    assert memory_router.tags == ["memory"]
    assert memory_router.prefix == "/memory"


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
        assert ("rate_limit_memory_write" in names) is writes, key


def noop() -> None:
    return None


def build_app(harness: Harness) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(memory_router, prefix="/v1")
    app.dependency_overrides[get_memory_service] = lambda: harness.service
    app.dependency_overrides[get_cursor_codec] = lambda: CursorCodec(b"test-secret")

    def current_user(request: Request) -> UUID:
        return UUID(request.headers[USER_HEADER])

    app.dependency_overrides[get_current_user_id] = current_user
    for route in routes().values():
        for call in dependency_calls(route.dependant):
            if getattr(call, "__name__", "").startswith("rate_limit_") or call is enforce_csrf:
                app.dependency_overrides[call] = noop  # type: ignore[index]
    return app


@pytest.fixture
async def harness() -> Harness:
    return build_harness()


@pytest.fixture
async def client(harness: Harness) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=build_app(harness)), base_url="http://test") as http:
        yield http


def as_user(user_id: UUID) -> dict[str, str]:
    return {USER_HEADER: str(user_id)}


async def test_create_returns_a_camel_case_view(client: AsyncClient) -> None:
    response = await client.post(
        "/v1/memory", json={"kind": "fact", "content": "Teaches grade nine."}, headers=as_user(USER)
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "active"
    assert body["kind"] == "fact"
    assert set(body) >= {"id", "createdAt", "updatedAt", "lastUsedAt", "sourceRef"}
    assert "embedding" not in body


async def test_request_bodies_forbid_extra_fields_and_bound_the_text(client: AsyncClient) -> None:
    extra = await client.post("/v1/memory", json={"content": "Ok.", "userId": str(OTHER)}, headers=as_user(USER))
    long = await client.post("/v1/memory", json={"content": "x" * 501}, headers=as_user(USER))
    empty = await client.post("/v1/memory", json={"content": "   "}, headers=as_user(USER))
    bad_kind = await client.post("/v1/memory", json={"kind": "secret", "content": "Ok."}, headers=as_user(USER))

    assert [r.status_code for r in (extra, long, empty, bad_kind)] == [422, 422, 422, 422]
    assert extra.json()["code"] == "validation_failed"


async def test_a_domain_error_is_an_rfc_9457_problem_with_a_stable_code(client: AsyncClient) -> None:
    await client.post("/v1/memory", json={"content": "Prefers short videos."}, headers=as_user(USER))

    duplicate = await client.post("/v1/memory", json={"content": "prefers short videos."}, headers=as_user(USER))

    assert duplicate.status_code == 409
    assert duplicate.headers["content-type"].startswith("application/problem+json")
    assert duplicate.json()["code"] == "memory_duplicate"
    assert duplicate.json()["type"] == "urn:motionile:problem:memory_duplicate"


async def test_the_approval_flow_over_http(client: AsyncClient, harness: Harness) -> None:
    proposal = harness.world.add(USER, "Prefers simple examples.", status="proposed", source="job")

    approved = await client.post(
        f"/v1/memory/{proposal.id}/approve",
        json={"content": "Prefers simple, concrete examples."},
        headers=as_user(USER),
    )
    again = await client.post(f"/v1/memory/{proposal.id}/approve", headers=as_user(USER))

    assert approved.status_code == 200
    assert approved.json()["status"] == "active"
    assert approved.json()["content"] == "Prefers simple, concrete examples."
    assert again.status_code == 409
    assert again.json()["code"] == "memory_not_proposed"


async def test_approve_accepts_an_empty_body(client: AsyncClient, harness: Harness) -> None:
    proposal = harness.world.add(USER, "Prefers simple examples.", status="proposed", source="job")

    response = await client.post(f"/v1/memory/{proposal.id}/approve", headers=as_user(USER))

    assert response.status_code == 200
    assert response.json()["content"] == "Prefers simple examples."


async def test_reject_and_delete_and_clear(client: AsyncClient, harness: Harness) -> None:
    proposal = harness.world.add(USER, "Maybe.", status="proposed", source="job")
    active = harness.world.add(USER, "Sure.")

    rejected = await client.post(f"/v1/memory/{proposal.id}/reject", headers=as_user(USER))
    deleted = await client.delete(f"/v1/memory/{active.id}", headers=as_user(USER))
    cleared = await client.delete("/v1/memory?status=rejected", headers=as_user(USER))

    assert rejected.json()["status"] == "rejected"
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert cleared.json() == {"deleted": 1}


async def test_the_summary_route_is_not_shadowed_by_the_id_route(client: AsyncClient, harness: Harness) -> None:
    harness.world.add(USER, "One.")

    response = await client.get("/v1/memory/summary", headers=as_user(USER))

    assert response.status_code == 200
    assert response.json()["counts"] == {"active": 1, "proposed": 0, "rejected": 0}
    assert response.json()["memoryEnabled"] is True


async def test_listing_paginates_and_filters(client: AsyncClient, harness: Harness) -> None:
    for index in range(3):
        harness.world.add(USER, f"Memory {index}.")
    harness.world.add(USER, "Proposal.", status="proposed", source="job")

    first = await client.get("/v1/memory?limit=2&status=active", headers=as_user(USER))
    second = await client.get(
        f"/v1/memory?limit=2&status=active&cursor={first.json()['nextCursor']}", headers=as_user(USER)
    )
    forged = await client.get("/v1/memory?cursor=abc.def", headers=as_user(USER))

    assert [item["content"] for item in first.json()["items"]] == ["Memory 2.", "Memory 1."]
    assert [item["content"] for item in second.json()["items"]] == ["Memory 0."]
    assert second.json()["nextCursor"] is None
    assert forged.status_code == 422
    assert forged.json()["code"] == "invalid_cursor"


async def test_every_id_route_treats_another_users_memory_as_not_found(client: AsyncClient, harness: Harness) -> None:
    foreign = harness.world.add(OTHER, "Private to the other user.", status="proposed", source="job")
    path = f"/v1/memory/{foreign.id}"

    responses = [
        await client.get(path, headers=as_user(USER)),
        await client.patch(path, json={"content": "Hijacked."}, headers=as_user(USER)),
        await client.delete(path, headers=as_user(USER)),
        await client.post(f"{path}/approve", headers=as_user(USER)),
        await client.post(f"{path}/reject", headers=as_user(USER)),
    ]

    assert [response.status_code for response in responses] == [404] * 5
    assert {response.json()["code"] for response in responses} == {"memory_not_found"}
    assert all("Private to the other user" not in response.text for response in responses)
    assert harness.world.memories[foreign.id].content == "Private to the other user."
    assert harness.world.memories[foreign.id].status == "proposed"


async def test_listing_and_clearing_never_touch_another_users_rows(client: AsyncClient, harness: Harness) -> None:
    harness.world.add(OTHER, "Foreign one.")
    harness.world.add(OTHER, "Foreign two.", status="proposed", source="job")

    listed = await client.get("/v1/memory", headers=as_user(USER))
    cleared = await client.delete("/v1/memory", headers=as_user(USER))

    assert listed.json()["items"] == []
    assert cleared.json() == {"deleted": 0}
    assert len(harness.world.of(OTHER)) == 2


async def test_a_malformed_id_is_a_validation_problem(client: AsyncClient) -> None:
    response = await client.get("/v1/memory/not-a-uuid", headers=as_user(USER))

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
