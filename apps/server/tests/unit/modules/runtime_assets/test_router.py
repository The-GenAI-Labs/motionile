from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any, get_args
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from tests.fakes.runtime_assets import RuntimeAssetWorld, ScriptedScreen
from tests.fakes.storage import InMemoryStorage
from tests.unit.modules.runtime_assets.support import ACTOR, lottie_bytes, png_bytes

from motionile.core.dependencies import get_cursor_codec
from motionile.core.errors import register_exception_handlers
from motionile.core.openapi import operation_id
from motionile.core.pagination import CursorCodec
from motionile.core.security.rbac import Principal, PrincipalKind
from motionile.modules.access import RuntimeAssetsManageDep
from motionile.modules.auth import enforce_csrf
from motionile.modules.runtime_assets import runtime_assets_admin_router
from motionile.modules.runtime_assets import service as service_module
from motionile.modules.runtime_assets.dependencies import get_runtime_asset_service
from motionile.modules.runtime_assets.domain import RuntimeAssetLimits
from motionile.modules.runtime_assets.service import RuntimeAssetDeps, RuntimeAssetService
from motionile.modules.runtime_assets.upload import TEXT_FIELDS, UPLOAD_SCHEMA_NAME, upload_schema

EXPECTED = {
    ("GET", "/admin/runtime-assets"): ("admin_runtime_assets_list_runtime_assets", 200, None),
    ("POST", "/admin/runtime-assets"): ("admin_runtime_assets_upload_runtime_asset", 201, "runtime_assets_manage"),
    ("GET", "/admin/runtime-assets/{asset_id}"): ("admin_runtime_assets_get_runtime_asset", 200, None),
    ("PATCH", "/admin/runtime-assets/{asset_id}"): (
        "admin_runtime_assets_update_runtime_asset",
        200,
        "runtime_assets_manage",
    ),
    ("POST", "/admin/runtime-assets/{asset_id}/enable"): (
        "admin_runtime_assets_enable_runtime_asset",
        200,
        "runtime_assets_manage",
    ),
    ("POST", "/admin/runtime-assets/{asset_id}/disable"): (
        "admin_runtime_assets_disable_runtime_asset",
        200,
        "runtime_assets_manage",
    ),
}
PERMISSION_CHECK = get_args(RuntimeAssetsManageDep)[1].dependency
FORM = {
    "kind": "lottie",
    "slug": "icon-check",
    "title": "Check mark",
    "description": "A check mark that draws itself.",
    "tags": "icon, success",
    "licence": "CC0-1.0",
    "licenceUrl": "https://creativecommons.org/publicdomain/zero/1.0/",
    "sourceUrl": "https://motionile.example/assets/icon-check",
    "author": "Motionile",
}


def dependency_calls(dependant: Dependant) -> list[object]:
    calls: list[object] = []
    for sub in dependant.dependencies:
        calls.append(sub.call)
        calls.extend(dependency_calls(sub))
    return calls


def routes() -> dict[tuple[str, str], APIRoute]:
    found: dict[tuple[str, str], APIRoute] = {}
    for route in runtime_assets_admin_router.routes:
        assert isinstance(route, APIRoute)
        assert route.methods is not None
        for method in route.methods:
            found[(method, route.path)] = route
    return found


def test_the_routes_are_exactly_the_documented_set() -> None:
    assert set(routes()) == set(EXPECTED)


def test_every_route_declares_operation_status_permission_and_rate_limits() -> None:
    for key, route in routes().items():
        name, status_code, policy = EXPECTED[key]
        calls = dependency_calls(route.dependant)
        names = {getattr(call, "__name__", "") for call in calls}
        permissions = {getattr(call, "permission", None) for call in calls}
        assert operation_id(route) == name
        assert route.status_code == status_code
        assert route.summary
        assert route.response_model is not None
        assert enforce_csrf in calls
        assert "rate_limit_api_default" in names
        assert "runtime.assets.manage" in permissions, key
        if policy is not None:
            assert f"rate_limit_{policy}" in names, key


def test_the_upload_route_documents_its_multipart_body() -> None:
    route = routes()[("POST", "/admin/runtime-assets")]
    names = {getattr(call, "__name__", "") for call in dependency_calls(route.dependant)}
    schema = upload_schema()

    assert "rate_limit_media_upload" in names
    assert route.openapi_extra is not None
    assert set(schema["properties"]) == TEXT_FIELDS | {"file", "preview"}
    assert schema["title"] == UPLOAD_SCHEMA_NAME


def noop() -> None:
    return None


def admin() -> Principal:
    return Principal(kind=PrincipalKind.USER, user_id=ACTOR, permissions=frozenset({"runtime.assets.manage"}))


def build_app(service: RuntimeAssetService) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(runtime_assets_admin_router, prefix="/v1")
    app.dependency_overrides[get_runtime_asset_service] = lambda: service
    app.dependency_overrides[get_cursor_codec] = lambda: CursorCodec(b"test-secret")
    app.dependency_overrides[PERMISSION_CHECK] = admin
    for route in routes().values():
        for call in dependency_calls(route.dependant):
            if getattr(call, "__name__", "").startswith("rate_limit_") or call is enforce_csrf:
                app.dependency_overrides[call] = noop  # type: ignore[index]
    return app


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> RuntimeAssetService:
    async def record(*arguments: Any, **options: Any) -> UUID:
        del arguments, options
        return ACTOR

    monkeypatch.setattr(service_module, "record_audit", record)
    world = RuntimeAssetWorld()
    return RuntimeAssetService(
        RuntimeAssetDeps(
            transaction=world.transaction,
            store=world.store,
            storage=InMemoryStorage(),
            screen=ScriptedScreen(),
            url_ttl=timedelta(seconds=60),
            limits=RuntimeAssetLimits(max_preview_bytes=4096),
        )
    )


@pytest.fixture
async def client(service: RuntimeAssetService) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=build_app(service)), base_url="http://test") as http:
        yield http


async def upload(client: AsyncClient, **overrides: Any) -> Any:
    data = {**FORM, **overrides}
    return await client.post(
        "/v1/admin/runtime-assets",
        data=data,
        files={"file": ("check.json", lottie_bytes(), "application/json")},
    )


async def test_an_upload_speaks_camel_case_and_starts_disabled(client: AsyncClient) -> None:
    response = await upload(client)

    assert response.status_code == 201
    body = response.json()
    assert body["slug"] == "icon-check"
    assert body["tags"] == ["icon", "success"]
    assert body["enabled"] is False
    assert body["attributionRequired"] is False
    assert body["licenceUrl"] == FORM["licenceUrl"]
    assert body["contentType"] == "application/json"
    assert len(body["sha256"]) == 64


async def test_the_full_lifecycle_lists_gets_edits_and_toggles(client: AsyncClient) -> None:
    created = (await upload(client)).json()
    asset = f"/v1/admin/runtime-assets/{created['id']}"

    listed = await client.get("/v1/admin/runtime-assets", params={"kind": "lottie"})
    fetched = await client.get(asset)
    edited = await client.patch(asset, json={"description": "A friendly tick.", "tags": ["icon"]})
    enabled = await client.post(f"{asset}/enable")
    disabled = await client.post(f"{asset}/disable")

    assert [item["id"] for item in listed.json()["items"]] == [created["id"]]
    assert listed.json()["nextCursor"] is None
    assert fetched.json()["title"] == "Check mark"
    assert edited.json()["tags"] == ["icon"]
    assert (enabled.json()["enabled"], disabled.json()["enabled"]) == (True, False)


async def test_upload_fields_are_validated_and_extra_parts_refused(client: AsyncClient) -> None:
    bad_slug = await upload(client, slug="Icon Check")
    bad_url = await upload(client, licenceUrl="http://insecure.example")
    bad_kind = await upload(client, kind="video")
    too_many_tags = await upload(client, tags=",".join(f"t{index}" for index in range(13)))
    extra = await upload(client, owner=str(ACTOR))
    missing_file = await client.post("/v1/admin/runtime-assets", data=FORM)

    assert [r.status_code for r in (bad_slug, bad_url, bad_kind, too_many_tags, extra, missing_file)] == [422] * 6


async def test_an_oversized_preview_is_payload_too_large(client: AsyncClient) -> None:
    response = await client.post(
        "/v1/admin/runtime-assets",
        data=FORM,
        files={
            "file": ("check.json", lottie_bytes(), "application/json"),
            "preview": ("preview.png", png_bytes(256, 256) + b"\x00" * 8192, "image/png"),
        },
    )

    assert response.status_code == 413
    assert response.json()["code"] == "runtime_asset_too_large"


async def test_problems_carry_stable_codes(client: AsyncClient) -> None:
    await upload(client)
    taken = await upload(client)
    expression = await client.post(
        "/v1/admin/runtime-assets",
        data={**FORM, "slug": "icon-x"},
        files={"file": ("x.json", b'{"v":"5","fr":30,"ip":0,"op":30,"w":10,"h":10,"layers":[],"x":"eval()"}', "a/b")},
    )
    missing = await client.get(f"/v1/admin/runtime-assets/{ACTOR}")
    empty = await client.patch(f"/v1/admin/runtime-assets/{ACTOR}", json={})
    cleared = await client.patch(f"/v1/admin/runtime-assets/{ACTOR}", json={"title": None})

    assert (taken.status_code, taken.json()["code"]) == (409, "runtime_asset_slug_taken")
    assert (expression.status_code, expression.json()["code"]) == (422, "lottie_expression")
    assert expression.headers["content-type"].startswith("application/problem+json")
    assert (missing.status_code, missing.json()["code"]) == (404, "runtime_asset_not_found")
    assert (empty.status_code, cleared.status_code) == (422, 422)
