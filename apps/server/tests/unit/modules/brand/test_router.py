from collections.abc import AsyncIterator
from datetime import timedelta
from uuid import UUID

import pytest
from fastapi import APIRouter, FastAPI, Request
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from tests.unit.modules.brand.support import OTHER, USER, Harness, MemoryStates, build_harness, logo_png

from motionile.core.dependencies import get_cursor_codec
from motionile.core.errors import register_exception_handlers
from motionile.core.openapi import operation_id
from motionile.core.pagination import CursorCodec
from motionile.modules.auth import enforce_csrf
from motionile.modules.brand import brand_admin_router, brand_fonts_router, brand_router
from motionile.modules.brand.dependencies import get_brand_preview_service, get_brand_service, get_current_user_id
from motionile.modules.brand.preview import BrandPreviewService, PreviewDeps
from motionile.modules.brand.runtime import BrandLimits

USER_HEADER = "x-test-user"
EXPECTED = {
    ("GET", "/brand-profiles"): ("brand_list_brand_profiles", 200, None),
    ("POST", "/brand-profiles"): ("brand_create_brand_profile", 201, "brand_write"),
    ("POST", "/brand-profiles/palette-check"): ("brand_check_brand_palette", 200, None),
    ("POST", "/brand-profiles/pronunciations/preview"): ("brand_preview_brand_pronunciation", 200, "brand_preview"),
    ("GET", "/brand-profiles/{profile_id}"): ("brand_get_brand_profile", 200, None),
    ("PATCH", "/brand-profiles/{profile_id}"): ("brand_update_brand_profile", 200, "brand_write"),
    ("DELETE", "/brand-profiles/{profile_id}"): ("brand_delete_brand_profile", 204, "brand_write"),
    ("POST", "/brand-profiles/{profile_id}/default"): ("brand_set_default_brand_profile", 200, "brand_write"),
    ("PUT", "/brand-profiles/{profile_id}/logo"): ("brand_upload_brand_logo", 200, "brand_logo"),
    ("DELETE", "/brand-profiles/{profile_id}/logo"): ("brand_delete_brand_logo", 200, "brand_write"),
    ("POST", "/brand-profiles/{profile_id}/palette-suggestion"): ("brand_suggest_brand_palette", 200, "brand_preview"),
    ("POST", "/brand-profiles/{profile_id}/preview"): ("brand_request_brand_preview", 202, "brand_render_preview"),
    ("GET", "/brand-profiles/{profile_id}/preview"): ("brand_get_brand_preview", 200, None),
    ("GET", "/brand/fonts"): ("brand_list_brand_fonts", 200, None),
    ("GET", "/admin/brand/fonts"): ("admin_brand_list_font_library", 200, None),
    ("GET", "/admin/brand/fonts/{key}"): ("admin_brand_get_font_library_entry", 200, None),
    ("PATCH", "/admin/brand/fonts/{key}"): ("admin_brand_update_font_library_entry", 200, "fonts_manage"),
}
ROUTERS: tuple[APIRouter, ...] = (brand_router, brand_fonts_router, brand_admin_router)


def dependency_calls(dependant: Dependant) -> list[object]:
    calls: list[object] = []
    for sub in dependant.dependencies:
        calls.append(sub.call)
        calls.extend(dependency_calls(sub))
    return calls


def routes() -> dict[tuple[str, str], APIRoute]:
    found: dict[tuple[str, str], APIRoute] = {}
    for router in ROUTERS:
        for route in router.routes:
            assert isinstance(route, APIRoute)
            assert route.methods is not None
            for method in route.methods:
                found[(method, route.path)] = route
    return found


def test_the_routes_are_exactly_the_documented_set() -> None:
    assert set(routes()) == set(EXPECTED)


def test_every_route_declares_its_operation_status_response_and_rate_limits() -> None:
    for key, route in routes().items():
        name, status_code, policy = EXPECTED[key]
        names = {getattr(call, "__name__", "") for call in dependency_calls(route.dependant)}
        assert operation_id(route) == name
        assert route.status_code == status_code
        assert route.summary
        assert (route.response_model is None) is (status_code == 204)
        assert enforce_csrf in dependency_calls(route.dependant)
        assert "rate_limit_api_default" in names
        if policy is not None:
            assert f"rate_limit_{policy}" in names, key


def test_admin_routes_require_the_font_permission() -> None:
    for (_, path), route in routes().items():
        if path.startswith("/admin/"):
            permissions = {getattr(call, "permission", None) for call in dependency_calls(route.dependant)}
            assert "brand.fonts.manage" in permissions, path


def noop() -> None:
    return None


def build_app(harness: Harness) -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(brand_router, prefix="/v1")
    app.include_router(brand_fonts_router, prefix="/v1")
    app.dependency_overrides[get_brand_service] = lambda: harness.service

    async def enqueue(user_id: UUID, profile_id: UUID, preview_id: UUID) -> None:
        del user_id, profile_id, preview_id

    previews = BrandPreviewService(
        PreviewDeps(
            brand=harness.service,
            states=MemoryStates(),
            storage=harness.storage,
            clock=harness.clock,
            url_ttl=timedelta(minutes=15),
            enqueue=enqueue,
        )
    )
    app.dependency_overrides[get_brand_preview_service] = lambda: previews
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
def harness() -> Harness:
    return build_harness()


@pytest.fixture
async def client(harness: Harness) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=build_app(harness)), base_url="http://test") as http:
        yield http


def as_user(user_id: UUID) -> dict[str, str]:
    return {USER_HEADER: str(user_id)}


async def test_create_and_list_speak_camel_case(client: AsyncClient) -> None:
    created = await client.post(
        "/v1/brand-profiles",
        json={"name": "Acme", "defaultHashtags": ["#Ship"], "endCard": {"enabled": True, "ctaText": "Try it"}},
        headers=as_user(USER),
    )
    assert created.status_code == 201
    body = created.json()
    assert body["isDefault"] is True
    assert body["defaultHashtags"] == ["Ship"]
    assert body["endCard"]["ctaText"] == "Try it"
    assert body["captionStyle"]["backgroundOpacityPercent"] == 60
    assert body["pronunciationSync"] == {"status": "none", "provider": None, "syncedAt": None}
    listed = await client.get("/v1/brand-profiles", headers=as_user(USER))
    assert [item["name"] for item in listed.json()["items"]] == ["Acme"]


async def test_request_bodies_forbid_extra_fields_and_bound_values(client: AsyncClient) -> None:
    extra = await client.post("/v1/brand-profiles", json={"name": "A", "userId": str(OTHER)}, headers=as_user(USER))
    long_name = await client.post("/v1/brand-profiles", json={"name": "x" * 81}, headers=as_user(USER))
    bad_colour = await client.post(
        "/v1/brand-profiles/palette-check",
        json={"palette": {"background": "red"}},
        headers=as_user(USER),
    )
    empty_update = await client.patch(f"/v1/brand-profiles/{OTHER}", json={}, headers=as_user(USER))
    null_name = await client.patch(f"/v1/brand-profiles/{OTHER}", json={"name": None}, headers=as_user(USER))
    assert [r.status_code for r in (extra, long_name, bad_colour, empty_update, null_name)] == [422] * 5


async def test_errors_are_problems_with_stable_codes(client: AsyncClient) -> None:
    missing = await client.get(f"/v1/brand-profiles/{USER}", headers=as_user(USER))
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith("application/problem+json")
    assert missing.json()["code"] == "brand_profile_not_found"
    low = await client.post(
        "/v1/brand-profiles",
        json={"name": "A", "captionStyle": {"font": "inter", "textColor": "#777777", "backgroundColor": "#FFFFFF"}},
        headers=as_user(USER),
    )
    assert low.status_code == 422
    assert low.json()["type"] == "urn:motionile:problem:palette_contrast_low"


async def test_another_users_profile_is_not_found(client: AsyncClient) -> None:
    created = (await client.post("/v1/brand-profiles", json={"name": "Mine"}, headers=as_user(USER))).json()
    for method, path in (
        ("GET", ""),
        ("DELETE", ""),
        ("POST", "/default"),
        ("DELETE", "/logo"),
        ("POST", "/palette-suggestion"),
    ):
        response = await client.request(method, f"/v1/brand-profiles/{created['id']}{path}", headers=as_user(OTHER))
        assert response.status_code == 404, (method, path)


async def test_a_logo_is_uploaded_as_bounded_multipart(client: AsyncClient, harness: Harness) -> None:
    created = (await client.post("/v1/brand-profiles", json={"name": "Mine"}, headers=as_user(USER))).json()
    url = f"/v1/brand-profiles/{created['id']}/logo"
    uploaded = await client.put(url, files={"file": ("logo.png", logo_png(), "image/png")}, headers=as_user(USER))
    assert uploaded.status_code == 200
    assert uploaded.json()["logo"]["format"] == "png"
    extra = await client.put(
        url, files={"file": ("a.png", logo_png(), "image/png")}, data={"note": "x"}, headers=as_user(USER)
    )
    assert extra.status_code == 422
    not_multipart = await client.put(url, content=logo_png(), headers=as_user(USER))
    assert not_multipart.status_code == 422
    harness.runtime.value = BrandLimits(3, 20, 20, 64)
    too_big = await client.put(url, files={"file": ("logo.png", logo_png(), "image/png")}, headers=as_user(USER))
    assert too_big.status_code == 413
    assert too_big.json()["code"] == "logo_too_large"


async def test_fonts_are_listed_for_signed_in_users(client: AsyncClient) -> None:
    response = await client.get("/v1/brand/fonts", headers=as_user(USER))
    assert response.status_code == 200
    assert {font["key"] for font in response.json()["items"]} == {"inter", "poppins", "geist"}
    assert set(response.json()["items"][0]) >= {"family", "licenseName", "sourcePackage", "isVariable"}


async def test_the_preview_is_accepted_owner_scoped_and_explains_refusals(client: AsyncClient) -> None:
    plain = (await client.post("/v1/brand-profiles", json={"name": "Plain"}, headers=as_user(USER))).json()
    refused = await client.post(f"/v1/brand-profiles/{plain['id']}/preview", headers=as_user(USER))
    assert refused.status_code == 409
    assert refused.json()["code"] == "brand_preview_unavailable"
    missing = await client.get(f"/v1/brand-profiles/{plain['id']}/preview", headers=as_user(USER))
    assert missing.status_code == 404
    assert missing.json()["code"] == "brand_preview_not_found"
    card = {"endCard": {"enabled": True, "ctaText": "Try it"}}
    branded = (await client.post("/v1/brand-profiles", json={"name": "Card", **card}, headers=as_user(USER))).json()
    accepted = await client.post(f"/v1/brand-profiles/{branded['id']}/preview", headers=as_user(USER))
    assert accepted.status_code == 202
    assert accepted.json()["status"] == "pending"
    assert accepted.json()["scenes"] == ["endCard"]
    polled = await client.get(f"/v1/brand-profiles/{branded['id']}/preview", headers=as_user(USER))
    assert polled.json()["previewId"] == accepted.json()["previewId"]
    foreign = await client.post(f"/v1/brand-profiles/{branded['id']}/preview", headers=as_user(OTHER))
    assert foreign.status_code == 404
