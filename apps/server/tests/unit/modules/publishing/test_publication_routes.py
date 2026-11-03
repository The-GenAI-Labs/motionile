from collections.abc import AsyncIterator, Callable
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient, Response
from tests.fakes.publications import OTHER_USER, PublicationRig
from tests.fakes.publishing import USER
from tests.fakes.settings import make_settings
from tests.unit.modules.publishing.engine_support import create, funded_rig

from motionile.core.dependencies import get_cursor_codec, get_settings_dependency
from motionile.core.errors import register_exception_handlers
from motionile.core.openapi import operation_id
from motionile.core.pagination import CursorCodec
from motionile.modules.auth import enforce_csrf
from motionile.modules.publishing import publications_router
from motionile.modules.publishing.dependencies import get_current_user_id
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.providers import ProviderCallError, Stage
from motionile.modules.publishing.publication_dependencies import get_publications_service, get_publish_flow

EXPECTED: dict[tuple[str, str], tuple[str, int, str, bool]] = {
    ("POST", "/publications"): ("publications_create_publication", 201, "rate_limit_publishing_write", False),
    ("GET", "/publications"): ("publications_list_publications", 200, "rate_limit_api_default", False),
    ("GET", "/publications/{publication_id}"): (
        "publications_get_publication",
        200,
        "rate_limit_api_default",
        False,
    ),
    ("PATCH", "/publications/{publication_id}"): (
        "publications_update_publication",
        200,
        "rate_limit_publishing_write",
        False,
    ),
    ("POST", "/publications/{publication_id}/validate"): (
        "publications_validate_publication",
        200,
        "rate_limit_publishing_write",
        False,
    ),
    ("GET", "/publications/{publication_id}/estimate"): (
        "publications_estimate_publication",
        200,
        "rate_limit_api_default",
        False,
    ),
    ("POST", "/publications/{publication_id}/publish"): (
        "publications_publish_publication",
        202,
        "rate_limit_publishing_publish",
        True,
    ),
    ("POST", "/publications/{publication_id}/cancel"): (
        "publications_cancel_publication",
        200,
        "rate_limit_publishing_write",
        False,
    ),
    ("POST", "/publications/{publication_id}/targets/{target_id}/retry"): (
        "publications_retry_publication_target",
        202,
        "rate_limit_publishing_publish",
        True,
    ),
    ("POST", "/publications/{publication_id}/targets/{target_id}/resolve"): (
        "publications_resolve_publication_target",
        200,
        "rate_limit_publishing_publish",
        True,
    ),
    ("GET", "/publications/{publication_id}/events"): (
        "publications_follow_publication_events",
        200,
        "rate_limit_api_default",
        False,
    ),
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
    for route in cast("list[Any]", publications_router.routes):
        assert isinstance(route, APIRoute)
        assert route.methods is not None
        for method in route.methods:
            found[(method, route.path)] = route
    return found


class PassThroughGuard:
    async def respond(self, content: object, *, status_code: int = 200, headers: Any = None) -> JSONResponse:
        return JSONResponse(jsonable_encoder(content, by_alias=True), status_code=status_code, headers=headers)


def noop() -> None:
    return None


def build_app(rig: PublicationRig) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(publications_router, prefix="/v1")
    app.dependency_overrides[get_publications_service] = lambda: rig.service
    app.dependency_overrides[get_publish_flow] = lambda: rig.flow
    app.dependency_overrides[get_cursor_codec] = lambda: CursorCodec(b"test-secret")
    app.dependency_overrides[get_current_user_id] = lambda: USER
    app.dependency_overrides[get_settings_dependency] = make_settings
    for route in routes().values():
        for call in dependency_calls(route.dependant):
            name = getattr(call, "__name__", "")
            if name.startswith("rate_limit_") or call is enforce_csrf:
                app.dependency_overrides[cast("Callable[..., Any]", call)] = noop
            elif name == "guard_request":
                app.dependency_overrides[cast("Callable[..., Any]", call)] = PassThroughGuard
    return app


@pytest.fixture
async def rig() -> PublicationRig:
    return await funded_rig((Platform.YOUTUBE,))


@pytest.fixture
async def client(rig: PublicationRig) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=build_app(rig)), base_url="http://test") as http:
        yield http


def test_the_routes_are_exactly_the_documented_set() -> None:
    assert set(routes()) == set(EXPECTED)
    assert publications_router.tags == ["publications"]


def test_every_route_declares_operation_status_summary_rate_limit_and_idempotency() -> None:
    for key, route in routes().items():
        name, status_code, limit, idempotent = EXPECTED[key]
        calls = dependency_calls(route.dependant)
        names = {getattr(call, "__name__", "") for call in calls}
        assert operation_id(route) == name
        assert route.status_code == status_code
        assert route.summary
        assert enforce_csrf in calls
        assert limit in names, key
        assert ("guard_request" in names) is idempotent, key
        assert (route.response_model is None) is key[1].endswith("/events")


async def test_a_publication_is_created_read_and_listed_in_camel_case(client: AsyncClient, rig: PublicationRig) -> None:
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)

    created = await client.post(
        "/v1/publications",
        json={"jobId": str(job.id), "masterCaption": "Hi", "targets": [{"accountId": str(account), "aspect": "16:9"}]},
    )
    body = created.json()
    fetched = await client.get(f"/v1/publications/{body['id']}")
    listed = await client.get("/v1/publications")

    assert created.status_code == 201
    assert set(body) >= {"id", "jobId", "status", "masterCaption", "scheduledAt", "summary", "targets"}
    assert set(body["targets"][0]) >= {"accountId", "dependsOn", "creditsReserved", "externalUrl", "warnings"}
    assert "state" not in body["targets"][0]
    assert fetched.json() == body
    assert [item["id"] for item in listed.json()["items"]] == [body["id"]]
    assert listed.json()["nextCursor"] is None


async def test_request_bodies_forbid_unknown_fields(client: AsyncClient, rig: PublicationRig) -> None:
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)

    extra = await client.post(
        "/v1/publications",
        json={"jobId": str(job.id), "targets": [{"accountId": str(account)}], "userId": str(OTHER_USER)},
    )
    empty = await client.post("/v1/publications", json={"jobId": str(job.id), "targets": []})

    assert extra.status_code == 422
    assert empty.status_code == 422


async def test_publishing_through_the_route_returns_202_and_other_users_get_404(
    client: AsyncClient, rig: PublicationRig
) -> None:
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    created = (
        await client.post(
            "/v1/publications", json={"jobId": str(job.id), "targets": [{"accountId": str(account), "aspect": "16:9"}]}
        )
    ).json()

    published = await client.post(f"/v1/publications/{created['id']}/publish")
    estimate = await client.get(f"/v1/publications/{created['id']}/estimate")
    cancelled = await client.post(f"/v1/publications/{created['id']}/cancel")
    stranger = await client.get(f"/v1/publications/{UUID(int=5)}")

    assert published.status_code == 202
    assert published.json()["status"] == "publishing"
    assert estimate.status_code == 200
    assert cancelled.status_code == 409
    assert cancelled.json()["code"] == "publication_not_cancellable"
    assert stranger.status_code == 404
    assert stranger.json()["code"] == "publication_not_found"


async def target_after(rig: PublicationRig, failure: ProviderCallError) -> tuple[UUID, UUID]:
    rig.runtime.credits[Platform.YOUTUBE] = 3
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9")
    await rig.flow.publish(USER, view.id)
    rig.script.fail_next(Stage.PUBLISH, failure)
    await rig.pump()
    rig.runtime.credits[Platform.YOUTUBE] = 5_000
    return view.id, view.targets[0].id


def assert_shortfall_problem(response: Response) -> None:
    body = response.json()
    assert response.status_code == 402
    assert response.headers["content-type"].startswith("application/problem+json")
    assert body["code"] == "insufficient_credits"
    assert body["type"] == "urn:motionile:problem:insufficient_credits"
    assert (body["available"], body["required"], body["shortfall"]) == (1_000, 5_000, 4_000)


async def test_publishing_without_enough_credits_is_a_402_problem_with_the_shortfall(
    client: AsyncClient, rig: PublicationRig
) -> None:
    rig.runtime.credits[Platform.YOUTUBE] = 5_000
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    view = await create(rig, job, [account], aspect="16:9")

    assert_shortfall_problem(await client.post(f"/v1/publications/{view.id}/publish"))


async def test_retrying_without_enough_credits_is_a_402_problem_with_the_shortfall(
    client: AsyncClient, rig: PublicationRig
) -> None:
    publication, target = await target_after(
        rig, ProviderCallError("bad caption", status_code=400, platform_code="invalid")
    )

    assert_shortfall_problem(await client.post(f"/v1/publications/{publication}/targets/{target}/retry"))


async def test_resolving_with_a_retry_without_enough_credits_is_a_402_problem_with_the_shortfall(
    client: AsyncClient, rig: PublicationRig
) -> None:
    publication, target = await target_after(rig, ProviderCallError("timed out", transport=True))

    response = await client.post(f"/v1/publications/{publication}/targets/{target}/resolve", json={"outcome": "retry"})

    assert_shortfall_problem(response)
    assert rig.target(target).status == "unknown"


async def test_another_users_publication_is_a_404_on_every_route(rig: PublicationRig) -> None:
    job = rig.add_job()
    account = rig.add_account(Platform.YOUTUBE)
    app = build_app(rig)
    view = await create(rig, job, [account], aspect="16:9")
    app.dependency_overrides[get_current_user_id] = lambda: OTHER_USER
    target = view.targets[0].id

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as stranger:
        attempts = [
            await stranger.get(f"/v1/publications/{view.id}"),
            await stranger.patch(f"/v1/publications/{view.id}", json={"masterCaption": "x"}),
            await stranger.post(f"/v1/publications/{view.id}/validate"),
            await stranger.get(f"/v1/publications/{view.id}/estimate"),
            await stranger.post(f"/v1/publications/{view.id}/publish"),
            await stranger.post(f"/v1/publications/{view.id}/cancel"),
            await stranger.post(f"/v1/publications/{view.id}/targets/{target}/retry"),
            await stranger.post(
                f"/v1/publications/{view.id}/targets/{target}/resolve",
                json={"outcome": "published", "url": "https://example.com/post"},
            ),
        ]

    assert {response.status_code for response in attempts} == {404}
