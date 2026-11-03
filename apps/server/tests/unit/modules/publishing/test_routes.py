import json
from collections.abc import AsyncIterator, Callable
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from fastapi import FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient, Response
from tests.fakes.publishing import OTHER, USER, PublishingHarness, make_harness
from tests.fakes.settings import make_settings

from motionile.core.dependencies import get_cursor_codec, get_settings_dependency
from motionile.core.errors import register_exception_handlers
from motionile.core.openapi import operation_id
from motionile.core.pagination import CursorCodec
from motionile.core.security.rbac import Principal, PrincipalKind
from motionile.core.tasks.registry import TASK_MODULES
from motionile.modules.access import RequirePermission
from motionile.modules.auth import enforce_csrf
from motionile.modules.auth.dependencies import oauth_principal
from motionile.modules.publishing import publishing_admin_router, publishing_router
from motionile.modules.publishing.account_limits import AccountLimitsService
from motionile.modules.publishing.dependencies import (
    get_account_limits_service,
    get_accounts_service,
    get_current_user_id,
)
from motionile.modules.publishing.providers import AccountIdentity, ProviderCallError, Stage

EXPECTED = {
    ("GET", "/publishing/connection-forms"): ("publishing_list_connection_forms", 200, None),
    ("GET", "/publishing/accounts"): ("publishing_list_accounts", 200, None),
    ("POST", "/publishing/accounts"): ("publishing_connect_account_with_key", 201, "rate_limit_publishing_write"),
    ("GET", "/publishing/accounts/{account_id}/limits"): (
        "publishing_read_account_limits",
        200,
        "rate_limit_publishing_limits",
    ),
    ("POST", "/publishing/accounts/{account_id}/validate"): (
        "publishing_validate_account",
        200,
        "rate_limit_publishing_write",
    ),
    ("DELETE", "/publishing/accounts/{account_id}"): (
        "publishing_disconnect_account",
        204,
        "rate_limit_publishing_write",
    ),
    ("POST", "/publishing/oauth/{platform}/start"): (
        "publishing_start_oauth_connection",
        200,
        "rate_limit_publishing_oauth",
    ),
    ("GET", "/publishing/oauth/{platform}/callback"): (
        "publishing_finish_oauth_connection",
        302,
        "rate_limit_publishing_oauth",
    ),
    ("GET", "/publishing/selections/{selection_id}"): (
        "publishing_get_connection_selection",
        200,
        "rate_limit_publishing_oauth",
    ),
    ("POST", "/publishing/selections/{selection_id}"): (
        "publishing_choose_connection_accounts",
        201,
        "rate_limit_publishing_oauth",
    ),
}
ADMIN_EXPECTED = {
    ("GET", "/admin/publishing/specs"): ("admin_publishing_list_platform_specs", 200),
    ("PATCH", "/admin/publishing/specs/{platform}"): ("admin_publishing_update_platform_spec", 200),
}
USER_HEADER = "x-test-user"
STATE_HEADER = "x-test-anonymous"
WEB_ORIGIN = "http://localhost:3000"


def dependency_calls(dependant: Dependant) -> list[object]:
    calls: list[object] = []
    for sub in dependant.dependencies:
        calls.append(sub.call)
        calls.extend(dependency_calls(sub))
    return calls


def routes_of(router: Any) -> dict[tuple[str, str], APIRoute]:
    found: dict[tuple[str, str], APIRoute] = {}
    for route in cast("list[Any]", router.routes):
        assert isinstance(route, APIRoute)
        assert route.methods is not None
        for method in route.methods:
            found[(method, route.path)] = route
    return found


def test_the_routes_are_exactly_the_documented_set() -> None:
    assert set(routes_of(publishing_router)) == set(EXPECTED)
    assert set(routes_of(publishing_admin_router)) == set(ADMIN_EXPECTED)
    assert publishing_router.tags == ["publishing"]
    assert publishing_admin_router.tags == ["admin-publishing"]


def test_every_route_declares_its_operation_status_response_and_rate_limits() -> None:
    for key, route in routes_of(publishing_router).items():
        name, status_code, limit = EXPECTED[key]
        names = {getattr(call, "__name__", "") for call in dependency_calls(route.dependant)}
        assert operation_id(route) == name
        assert route.status_code == status_code
        assert route.summary
        assert (route.response_model is None) is (status_code in {204, 302})
        assert enforce_csrf in dependency_calls(route.dependant)
        assert "rate_limit_api_default" in names
        for policy in ("rate_limit_publishing_write", "rate_limit_publishing_oauth", "rate_limit_publishing_limits"):
            assert (policy in names) is (policy == limit), key


def test_every_admin_route_requires_the_spec_permission_and_declares_its_operation() -> None:
    for key, route in routes_of(publishing_admin_router).items():
        name, status_code = ADMIN_EXPECTED[key]
        calls = dependency_calls(route.dependant)
        permissions = {call.permission for call in calls if isinstance(call, RequirePermission)}
        assert operation_id(route) == name
        assert route.status_code == status_code
        assert route.response_model is not None
        assert route.summary
        assert permissions == {"publishing.specs.manage"}
        assert enforce_csrf in calls


def test_the_refresh_task_is_registered_with_the_worker() -> None:
    assert "motionile.modules.publishing.tasks" in TASK_MODULES


def noop() -> None:
    return None


def build_app(harness: PublishingHarness) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(publishing_router, prefix="/v1")
    app.dependency_overrides[get_accounts_service] = lambda: harness.service
    limits = AccountLimitsService(harness.service, harness.states_store, harness.keys, harness.clock)
    app.dependency_overrides[get_account_limits_service] = lambda: limits
    app.dependency_overrides[get_cursor_codec] = lambda: CursorCodec(b"test-secret")
    app.dependency_overrides[get_settings_dependency] = make_settings

    def current_user(request: Request) -> UUID:
        return UUID(request.headers[USER_HEADER])

    def maybe_principal(request: Request) -> Principal | None:
        if request.headers.get(STATE_HEADER) == "yes" or USER_HEADER not in request.headers:
            return None
        return Principal(PrincipalKind.USER, user_id=UUID(request.headers[USER_HEADER]))

    app.dependency_overrides[get_current_user_id] = current_user
    app.dependency_overrides[oauth_principal] = maybe_principal
    for route in routes_of(publishing_router).values():
        for call in dependency_calls(route.dependant):
            if getattr(call, "__name__", "").startswith("rate_limit_") or call is enforce_csrf:
                app.dependency_overrides[cast("Callable[..., Any]", call)] = noop
    return app


@pytest.fixture
async def harness() -> PublishingHarness:
    built = make_harness()
    built.script.identities = [AccountIdentity("channel-1", handle="@motion", display_name="Motion")]
    return built


@pytest.fixture
async def client(harness: PublishingHarness) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=build_app(harness)), base_url="http://test") as http:
        yield http


def as_user(user_id: UUID) -> dict[str, str]:
    return {USER_HEADER: str(user_id)}


def state_of(response: Response) -> str:
    return parse_qs(urlsplit(str(response.json()["authorizationUrl"])).query)["state"][0]


def location_of(response: Response) -> tuple[str, dict[str, list[str]]]:
    parts = urlsplit(response.headers["location"])
    return f"{parts.scheme}://{parts.netloc}{parts.path}", parse_qs(parts.query)


async def test_connecting_with_a_key_returns_a_camel_case_view_without_credentials(client: AsyncClient) -> None:
    response = await client.post(
        "/v1/publishing/accounts",
        json={"platform": "devto", "credentials": {"api_key": "valid-key-0123456789"}},
        headers=as_user(USER),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["platform"] == "devto"
    assert body["status"] == "active"
    assert set(body) >= {"id", "externalAccountId", "displayName", "avatarUrl", "lastValidatedAt", "tokenExpiresAt"}
    assert "valid-key" not in json.dumps(body)
    assert not {"credentials", "accessToken", "refreshToken", "ciphertext"} & set(body)


async def test_request_bodies_forbid_extra_fields_and_bound_the_credentials(client: AsyncClient) -> None:
    key = {"api_key": "valid-key-0123456789"}
    extra = await client.post(
        "/v1/publishing/accounts",
        json={"platform": "devto", "credentials": key, "userId": str(OTHER)},
        headers=as_user(USER),
    )
    empty = await client.post(
        "/v1/publishing/accounts", json={"platform": "devto", "credentials": {}}, headers=as_user(USER)
    )
    long = await client.post(
        "/v1/publishing/accounts",
        json={"platform": "devto", "credentials": {"api_key": "x" * 5000}},
        headers=as_user(USER),
    )
    too_many = await client.post(
        "/v1/publishing/accounts",
        json={"platform": "devto", "credentials": {f"field_{index}": "v" for index in range(9)}},
        headers=as_user(USER),
    )
    bad_platform = await client.post(
        "/v1/publishing/accounts", json={"platform": "myspace", "credentials": key}, headers=as_user(USER)
    )

    assert [r.status_code for r in (extra, empty, long, too_many, bad_platform)] == [422] * 5
    assert extra.json()["code"] == "validation_failed"


async def test_a_domain_error_is_an_rfc_9457_problem_with_a_stable_code(client: AsyncClient) -> None:
    response = await client.post(
        "/v1/publishing/accounts",
        json={"platform": "devto", "credentials": {"api_key": "invalid"}},
        headers=as_user(USER),
    )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "credentials_rejected"
    assert response.json()["type"] == "urn:motionile:problem:credentials_rejected"


async def test_listing_validating_and_disconnecting_are_owner_scoped(client: AsyncClient) -> None:
    created = await client.post(
        "/v1/publishing/accounts",
        json={"platform": "devto", "credentials": {"api_key": "valid-key-0123456789"}},
        headers=as_user(USER),
    )
    account_id = created.json()["id"]

    mine = await client.get("/v1/publishing/accounts", headers=as_user(USER))
    theirs = await client.get("/v1/publishing/accounts", headers=as_user(OTHER))
    stranger_validate = await client.post(f"/v1/publishing/accounts/{account_id}/validate", headers=as_user(OTHER))
    stranger_disconnect = await client.delete(f"/v1/publishing/accounts/{account_id}", headers=as_user(OTHER))
    validated = await client.post(f"/v1/publishing/accounts/{account_id}/validate", headers=as_user(USER))
    disconnected = await client.delete(f"/v1/publishing/accounts/{account_id}", headers=as_user(USER))
    after = await client.get("/v1/publishing/accounts", headers=as_user(USER))

    assert [item["id"] for item in mine.json()["items"]] == [account_id]
    assert mine.json()["nextCursor"] is None
    assert theirs.json()["items"] == []
    assert stranger_validate.status_code == 404
    assert stranger_validate.json()["code"] == "account_not_found"
    assert stranger_disconnect.status_code == 404
    assert validated.status_code == 200
    assert disconnected.status_code == 204
    assert disconnected.content == b""
    assert after.json()["items"] == []


async def test_account_limits_are_camel_case_owner_scoped_and_carry_no_credentials(
    client: AsyncClient, harness: PublishingHarness
) -> None:
    start = await client.post("/v1/publishing/oauth/youtube/start", json={}, headers=as_user(USER))
    await client.get(
        "/v1/publishing/oauth/youtube/callback",
        params={"code": "auth-code", "state": state_of(start)},
        headers=as_user(USER),
    )
    (account,) = harness.world.accounts.values()
    path = f"/v1/publishing/accounts/{account.id}/limits"

    mine = await client.get(path, headers=as_user(USER))
    stranger = await client.get(path, headers=as_user(OTHER))
    missing = await client.get(f"/v1/publishing/accounts/{UUID(int=1)}/limits", headers=as_user(USER))

    assert mine.status_code == 200
    body = mine.json()
    assert set(body) == {
        "accountId",
        "platform",
        "audited",
        "maxDurationMs",
        "maxSizeBytes",
        "remainingPosts",
        "resetsAt",
        "privacyOptions",
        "creator",
        "quota",
        "fetchedAt",
    }
    assert body["audited"] is False
    assert "fake-access" not in json.dumps(body)
    assert stranger.status_code == 404
    assert stranger.json()["code"] == "account_not_found"
    assert missing.status_code == 404


async def test_a_platform_failure_while_reading_limits_is_a_problem_with_a_stable_code(
    client: AsyncClient, harness: PublishingHarness
) -> None:
    start = await client.post("/v1/publishing/oauth/youtube/start", json={}, headers=as_user(USER))
    await client.get(
        "/v1/publishing/oauth/youtube/callback",
        params={"code": "auth-code", "state": state_of(start)},
        headers=as_user(USER),
    )
    (account,) = harness.world.accounts.values()
    harness.script.fail_next(Stage.LIMITS, ProviderCallError("down", status_code=503))

    response = await client.get(f"/v1/publishing/accounts/{account.id}/limits", headers=as_user(USER))

    assert response.status_code == 502
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "platform_unavailable"


async def test_starting_oauth_returns_the_authorization_address(client: AsyncClient) -> None:
    response = await client.post("/v1/publishing/oauth/youtube/start", json={}, headers=as_user(USER))

    assert response.status_code == 200
    query = parse_qs(urlsplit(str(response.json()["authorizationUrl"])).query)
    assert {"state", "redirect_uri", "scope", "code_challenge"} <= set(query)


async def test_starting_oauth_for_an_unknown_variant_or_platform_is_refused(client: AsyncClient) -> None:
    variant = await client.post("/v1/publishing/oauth/youtube/start", json={"variant": "pages"}, headers=as_user(USER))
    unknown = await client.post("/v1/publishing/oauth/myspace/start", json={}, headers=as_user(USER))
    kind = await client.post("/v1/publishing/oauth/devto/start", json={}, headers=as_user(USER))

    assert variant.status_code == 422
    assert variant.json()["code"] == "connection_variant_unknown"
    assert unknown.status_code == 422
    assert kind.status_code == 422
    assert kind.json()["code"] == "connection_kind_mismatch"


async def test_the_callback_connects_the_account_and_redirects_to_the_connections_page(
    client: AsyncClient, harness: PublishingHarness
) -> None:
    start = await client.post("/v1/publishing/oauth/youtube/start", json={}, headers=as_user(USER))
    state = state_of(start)

    response = await client.get(
        "/v1/publishing/oauth/youtube/callback",
        params={"code": "auth-code", "state": state, "scope": "ignored", "iss": "ignored"},
        headers=as_user(USER),
    )

    assert response.status_code == 302
    assert response.headers["cache-control"] == "no-store"
    base, query = location_of(response)
    assert base == f"{WEB_ORIGIN}/settings/connections"
    assert query == {"result": ["connected"], "platform": ["youtube"]}
    assert len(harness.world.accounts) == 1
    assert "auth-code" not in response.headers["location"]


async def test_the_callback_reports_failures_by_redirect_with_a_stable_code(client: AsyncClient) -> None:
    start = await client.post("/v1/publishing/oauth/youtube/start", json={}, headers=as_user(USER))
    state = state_of(start)
    path = "/v1/publishing/oauth/youtube/callback"

    anonymous = await client.get(path, params={"code": "c", "state": state}, headers={STATE_HEADER: "yes"})
    denied = await client.get(path, params={"error": "access_denied", "state": state}, headers=as_user(USER))
    incomplete = await client.get(path, params={"state": state}, headers=as_user(USER))
    stranger = await client.get(path, params={"code": "c", "state": state}, headers=as_user(OTHER))
    replay = await client.get(path, params={"code": "c", "state": state}, headers=as_user(USER))

    assert location_of(anonymous)[1] == {"result": ["failed"], "platform": ["youtube"], "code": ["unauthenticated"]}
    assert location_of(denied)[1] == {"result": ["denied"], "platform": ["youtube"]}
    assert location_of(incomplete)[1]["code"] == ["oauth_callback_invalid"]
    assert location_of(stranger)[1]["code"] == ["oauth_state_invalid"]
    assert location_of(replay)[1]["code"] == ["oauth_state_invalid"]
    assert all(r.status_code == 302 for r in (anonymous, denied, incomplete, stranger, replay))


async def test_the_selection_flow_lists_candidates_and_connects_the_chosen_ones(
    client: AsyncClient, harness: PublishingHarness
) -> None:
    harness.script.selects_account = True
    harness.script.identities = [AccountIdentity("page-1", handle="one"), AccountIdentity("page-2", handle="two")]
    start = await client.post("/v1/publishing/oauth/youtube/start", json={}, headers=as_user(USER))
    state = state_of(start)
    callback = await client.get(
        "/v1/publishing/oauth/youtube/callback", params={"code": "c", "state": state}, headers=as_user(USER)
    )
    _, query = location_of(callback)
    assert query["result"] == ["selection"]
    selection_id = query["selection"][0]

    listed = await client.get(f"/v1/publishing/selections/{selection_id}", headers=as_user(USER))
    stranger = await client.get(f"/v1/publishing/selections/{selection_id}", headers=as_user(OTHER))
    invalid = await client.post(
        f"/v1/publishing/selections/{selection_id}", json={"externalAccountIds": ["nope"]}, headers=as_user(USER)
    )
    again = await client.get(f"/v1/publishing/selections/{selection_id}", headers=as_user(USER))
    chosen = await client.post(
        f"/v1/publishing/selections/{selection_id}", json={"externalAccountIds": ["page-2"]}, headers=as_user(USER)
    )

    assert [c["externalAccountId"] for c in listed.json()["candidates"]] == ["page-1", "page-2"]
    assert "fake-access" not in listed.text
    assert listed.json()["platform"] == "youtube"
    assert stranger.status_code == 404
    assert invalid.status_code == 422
    assert again.status_code == 200
    assert chosen.status_code == 201
    assert (await client.get(f"/v1/publishing/selections/{selection_id}", headers=as_user(USER))).status_code == 404


async def test_choosing_accounts_creates_them_once_and_rejects_duplicates_in_the_request(
    client: AsyncClient, harness: PublishingHarness
) -> None:
    harness.script.selects_account = True
    harness.script.identities = [AccountIdentity("page-1"), AccountIdentity("page-2")]
    start = await client.post("/v1/publishing/oauth/youtube/start", json={}, headers=as_user(USER))
    state = state_of(start)
    callback = await client.get(
        "/v1/publishing/oauth/youtube/callback", params={"code": "c", "state": state}, headers=as_user(USER)
    )
    selection_id = location_of(callback)[1]["selection"][0]

    duplicated = await client.post(
        f"/v1/publishing/selections/{selection_id}",
        json={"externalAccountIds": ["page-1", "page-1"]},
        headers=as_user(USER),
    )
    chosen = await client.post(
        f"/v1/publishing/selections/{selection_id}",
        json={"externalAccountIds": ["page-1", "page-2"]},
        headers=as_user(USER),
    )

    assert duplicated.status_code == 422
    assert chosen.status_code == 201
    assert [a["externalAccountId"] for a in chosen.json()["accounts"]] == ["page-1", "page-2"]
    assert "credentials" not in chosen.text
