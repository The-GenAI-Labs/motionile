from collections.abc import AsyncIterator, Callable
from typing import Any, cast
from urllib.parse import urlencode

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from tests.fakes.platform_callbacks import (
    ASID,
    META_SECRET,
    THREADS_SECRET,
    WEB_ORIGIN,
    CallbackHarness,
    add_account,
    make_callback_harness,
    payload_for,
    sign_request,
)

from motionile.core.config import CorsSettings, PublishingSettings
from motionile.core.errors import register_exception_handlers
from motionile.core.middleware.origin_guard import OriginGuardMiddleware
from motionile.core.openapi import operation_id
from motionile.modules.auth import enforce_csrf
from motionile.modules.publishing import publishing_callbacks_router
from motionile.modules.publishing.callbacks import CallbackSource
from motionile.modules.publishing.callbacks_dependencies import callback_secrets, get_callbacks_service
from motionile.modules.publishing.callbacks_router import MAX_BODY_BYTES

EXPECTED = {
    ("POST", "/publishing/callbacks/meta/deauthorize"): (
        "callbacks_receive_meta_deauthorization",
        200,
        "publishing_callbacks",
    ),
    ("POST", "/publishing/callbacks/meta/data-deletion"): (
        "callbacks_receive_meta_data_deletion",
        200,
        "publishing_callbacks",
    ),
    ("POST", "/publishing/callbacks/threads/uninstall"): (
        "callbacks_receive_threads_uninstall",
        200,
        "publishing_callbacks",
    ),
    ("POST", "/publishing/callbacks/threads/delete"): ("callbacks_receive_threads_delete", 200, "publishing_callbacks"),
    ("GET", "/publishing/callbacks/data-deletion/{confirmation_code}"): (
        "callbacks_read_deletion_status",
        200,
        "publishing_callback_status",
    ),
}
FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def dependency_calls(dependant: Dependant) -> list[object]:
    calls: list[object] = []
    for sub in dependant.dependencies:
        calls.append(sub.call)
        calls.extend(dependency_calls(sub))
    return calls


def routes_of() -> dict[tuple[str, str], APIRoute]:
    found: dict[tuple[str, str], APIRoute] = {}
    for route in cast("list[Any]", publishing_callbacks_router.routes):
        assert isinstance(route, APIRoute)
        assert route.methods is not None
        for method in route.methods:
            found[(method, route.path)] = route
    return found


def noop() -> None:
    return None


def build_app(harness: CallbackHarness) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(publishing_callbacks_router, prefix="/v1")
    app.dependency_overrides[get_callbacks_service] = lambda: harness.service
    for route in routes_of().values():
        for call in dependency_calls(route.dependant):
            if getattr(call, "__name__", "").startswith("rate_limit_"):
                app.dependency_overrides[cast("Callable[..., Any]", call)] = noop
    return app


@pytest.fixture
def harness() -> CallbackHarness:
    return make_callback_harness()


@pytest.fixture
async def client(harness: CallbackHarness) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=build_app(harness)), base_url="http://test") as http:
        yield http


def form(signed: str) -> bytes:
    return urlencode({"signed_request": signed}).encode()


def test_the_routes_are_exactly_the_documented_set_with_the_exact_threads_paths() -> None:
    assert set(routes_of()) == set(EXPECTED)
    assert publishing_callbacks_router.prefix == "/publishing/callbacks"
    assert ("POST", "/publishing/callbacks/threads/uninstall") in routes_of()
    assert ("POST", "/publishing/callbacks/threads/delete") in routes_of()


def test_every_callback_declares_its_operation_status_response_and_rate_limit() -> None:
    for key, route in routes_of().items():
        name, status_code, policy = EXPECTED[key]
        names = {getattr(call, "__name__", "") for call in dependency_calls(route.dependant)}
        assert operation_id(route) == name
        assert route.status_code == status_code
        assert route.response_model is not None
        assert route.summary
        assert f"rate_limit_{policy}" in names
        assert enforce_csrf not in dependency_calls(route.dependant)
        assert 401 in {int(code) for code in route.responses} or key[0] == "GET"


def test_the_callback_prefix_is_exempt_from_the_origin_guard_by_default() -> None:
    exempt = CorsSettings().origin_guard_exempt_prefixes

    assert "/v1/publishing/callbacks" in exempt
    assert all(f"/v1{path}".startswith("/v1/publishing/callbacks") for _, path in EXPECTED)


async def test_the_origin_guard_lets_the_platform_callbacks_through_but_still_guards_other_posts(
    harness: CallbackHarness,
) -> None:
    app = build_app(harness)

    @app.post("/v1/publishing/accounts")
    async def guarded() -> dict[str, str]:
        return {"status": "ok"}

    app.add_middleware(
        OriginGuardMiddleware,
        allowed_origins=["http://localhost:3000"],
        exempt_path_prefixes=CorsSettings().origin_guard_exempt_prefixes,
    )
    foreign = {"Origin": "https://www.facebook.com", **FORM}
    add_account(harness.world, "facebook")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        callback = await http.post(
            "/v1/publishing/callbacks/meta/deauthorize",
            content=form(sign_request(payload_for(), META_SECRET)),
            headers=foreign,
        )
        control = await http.post("/v1/publishing/accounts", headers=foreign)

    assert callback.status_code == 200
    assert control.status_code == 403
    assert control.json()["code"] == "origin_not_allowed"


async def test_deauthorizing_answers_ok_and_revokes_the_accounts(client: AsyncClient, harness: CallbackHarness) -> None:
    account = add_account(harness.world, "instagram")

    response = await client.post(
        "/v1/publishing/callbacks/meta/deauthorize",
        content=form(sign_request(payload_for(), META_SECRET)),
        headers=FORM,
    )

    assert response.status_code == 200
    assert response.json() == {"status": "processed"}
    assert account.status == "revoked"


async def test_the_data_deletion_answer_uses_the_exact_keys_meta_expects(
    client: AsyncClient, harness: CallbackHarness
) -> None:
    add_account(harness.world, "facebook")

    response = await client.post(
        "/v1/publishing/callbacks/meta/data-deletion",
        content=form(sign_request(payload_for(), META_SECRET)),
        headers=FORM,
    )

    body = response.json()
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert set(body) == {"url", "confirmation_code"}
    assert body["url"] == f"{WEB_ORIGIN}/legal/data-deletion?code={body['confirmation_code']}"
    assert body["confirmation_code"].isalnum()


async def test_the_threads_callbacks_use_the_threads_secret(client: AsyncClient, harness: CallbackHarness) -> None:
    uninstalled = add_account(harness.world, "threads")
    signed = sign_request(payload_for(), THREADS_SECRET)

    uninstall = await client.post("/v1/publishing/callbacks/threads/uninstall", content=form(signed), headers=FORM)
    delete = await client.post("/v1/publishing/callbacks/threads/delete", content=form(signed), headers=FORM)
    wrong_secret = await client.post(
        "/v1/publishing/callbacks/threads/delete", content=form(sign_request(payload_for(), META_SECRET)), headers=FORM
    )

    assert uninstall.json() == {"status": "processed"}
    assert set(delete.json()) == {"url", "confirmation_code"}
    assert wrong_secret.status_code == 401
    assert uninstalled.status == "disconnected"


@pytest.mark.parametrize(
    "path",
    [
        "/v1/publishing/callbacks/meta/deauthorize",
        "/v1/publishing/callbacks/meta/data-deletion",
        "/v1/publishing/callbacks/threads/uninstall",
        "/v1/publishing/callbacks/threads/delete",
    ],
)
async def test_an_invalid_signature_is_a_401_problem_that_changes_nothing(
    client: AsyncClient, harness: CallbackHarness, path: str
) -> None:
    account = add_account(harness.world, "facebook")
    add_account(harness.world, "threads")
    forged = sign_request(payload_for(), SecretStr("attacker"))

    response = await client.post(path, content=form(forged), headers=FORM)

    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "signed_request_invalid"
    assert account.status == "active"
    assert harness.world.audits == []


async def test_a_missing_or_duplicated_field_is_a_400(client: AsyncClient) -> None:
    signed = sign_request(payload_for(), META_SECRET)
    path = "/v1/publishing/callbacks/meta/deauthorize"

    nothing = await client.post(path, content=b"", headers=FORM)
    wrong_name = await client.post(path, content=urlencode({"other": signed}).encode(), headers=FORM)
    twice = await client.post(path, content=form(signed) + b"&" + form(signed), headers=FORM)
    blank = await client.post(path, content=b"signed_request=", headers=FORM)
    json_body = await client.post(path, json={"signed_request": signed})

    assert [r.status_code for r in (nothing, wrong_name, twice, blank, json_body)] == [400] * 5
    assert nothing.json()["code"] == "signed_request_missing"


async def test_an_oversized_body_is_refused_with_413(client: AsyncClient) -> None:
    response = await client.post(
        "/v1/publishing/callbacks/meta/deauthorize", content=b"signed_request=" + b"a" * MAX_BODY_BYTES, headers=FORM
    )

    assert response.status_code == 413
    assert response.json()["code"] == "signed_request_too_large"


async def test_a_platform_without_a_secret_answers_503() -> None:
    unconfigured = make_callback_harness(secrets={})
    async with AsyncClient(transport=ASGITransport(app=build_app(unconfigured)), base_url="http://test") as http:
        response = await http.post(
            "/v1/publishing/callbacks/meta/deauthorize",
            content=form(sign_request(payload_for(), META_SECRET)),
            headers=FORM,
        )

    assert response.status_code == 503
    assert response.json()["code"] == "platform_not_configured"


async def test_the_status_page_reads_a_request_by_its_code_in_camel_case(
    client: AsyncClient, harness: CallbackHarness
) -> None:
    add_account(harness.world, "facebook")
    receipt = await client.post(
        "/v1/publishing/callbacks/meta/data-deletion",
        content=form(sign_request(payload_for(), META_SECRET)),
        headers=FORM,
    )
    code = receipt.json()["confirmation_code"]

    response = await client.get(f"/v1/publishing/callbacks/data-deletion/{code}")

    assert response.status_code == 200
    body = response.json()
    assert body["confirmationCode"] == code
    assert (body["status"], body["source"], body["accountsRemoved"]) == ("completed", "meta", 1)
    assert "completedAt" in body
    assert ASID not in response.text


async def test_unknown_and_malformed_codes_are_404_or_422(client: AsyncClient) -> None:
    unknown = await client.get("/v1/publishing/callbacks/data-deletion/" + "a" * 32)
    malformed = await client.get("/v1/publishing/callbacks/data-deletion/short")
    hostile = await client.get("/v1/publishing/callbacks/data-deletion/..%2f..%2fetc")

    assert unknown.status_code == 404
    assert unknown.json()["code"] == "deletion_request_not_found"
    assert malformed.status_code == 422
    assert hostile.status_code in {404, 422}


def test_the_secrets_come_from_the_app_matching_each_source() -> None:
    settings = PublishingSettings(
        facebook_app_id="fb",
        facebook_app_secret=META_SECRET,
        threads_app_id="th",
        threads_app_secret=THREADS_SECRET,
    )

    assert [item.get_secret_value() for item in callback_secrets(settings, CallbackSource.META)] == [
        META_SECRET.get_secret_value()
    ]
    assert [item.get_secret_value() for item in callback_secrets(settings, CallbackSource.THREADS)] == [
        THREADS_SECRET.get_secret_value()
    ]
    assert callback_secrets(PublishingSettings(), CallbackSource.META) == []
