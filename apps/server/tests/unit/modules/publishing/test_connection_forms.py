from collections.abc import AsyncIterator, Callable
from typing import Any, cast
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from tests.fakes.resources import make_resources
from tests.fakes.settings import make_settings

from motionile.core.config import ProvidersMode
from motionile.core.errors import register_exception_handlers
from motionile.modules.auth import enforce_csrf
from motionile.modules.publishing import Platform, publishing_router
from motionile.modules.publishing.connection_catalog import connection_views
from motionile.modules.publishing.dependencies import get_current_user_id
from motionile.modules.publishing.providers import ProviderRegistry, provider_registry
from motionile.modules.publishing.providers.fake import FakeScript, register_fake_provider

USER = UUID("01939a5e-0000-7000-8000-0000000000d1")
API_KEY_PLATFORMS = {Platform.DEVTO, Platform.HASHNODE, Platform.WORDPRESS, Platform.GHOST}


def dependency_calls(dependant: Dependant) -> list[object]:
    calls: list[object] = []
    for sub in dependant.dependencies:
        calls.append(sub.call)
        calls.extend(dependency_calls(sub))
    return calls


def noop() -> None:
    return None


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    resources = make_resources(make_settings(providers_mode=ProvidersMode.LIVE))
    app.state.resources = resources
    register_exception_handlers(app)
    app.include_router(publishing_router, prefix="/v1")
    app.dependency_overrides[get_current_user_id] = lambda: USER
    for route in publishing_router.routes:
        assert isinstance(route, APIRoute)
        for call in dependency_calls(route.dependant):
            if getattr(call, "__name__", "").startswith("rate_limit_") or call is enforce_csrf:
                app.dependency_overrides[cast("Callable[..., Any]", call)] = noop
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http
    await resources.aclose()


def test_every_registered_api_key_provider_describes_each_field_with_instructions() -> None:
    views = {view.platform: view for view in connection_views(provider_registry)}

    for platform in API_KEY_PLATFORMS:
        view = views[platform]
        assert view.credential_fields
        assert all(field.help for field in view.credential_fields), platform
        assert any(field.secret for field in view.credential_fields), platform


def test_views_are_sorted_and_copy_the_descriptor_without_inventing_fields() -> None:
    registry = ProviderRegistry()
    register_fake_provider(registry, Platform.X, FakeScript())
    register_fake_provider(registry, Platform.DEVTO, FakeScript())

    views = connection_views(registry)

    assert [view.platform for view in views] == [Platform.DEVTO, Platform.X]
    devto = views[0]
    assert (devto.kind.value, devto.content_kind.value, devto.variants) == ("api_key", "article", ["default"])
    assert [(item.name, item.label, item.secret, item.required) for item in devto.credential_fields] == [
        ("api_key", "API key", True, True)
    ]
    assert views[1].credential_fields == []


async def test_the_route_returns_camel_case_field_help_and_never_a_credential(client: AsyncClient) -> None:
    response = await client.get("/v1/publishing/connection-forms")

    assert response.status_code == 200
    items = {item["platform"]: item for item in response.json()["items"]}
    wordpress = items["wordpress"]
    assert wordpress["kind"] == "api_key"
    assert wordpress["contentKind"] == "article"
    assert [field["name"] for field in wordpress["credentialFields"]] == [
        "site_url",
        "username",
        "application_password",
    ]
    password = wordpress["credentialFields"][2]
    assert password["secret"] is True
    assert password["maxLength"] == 128
    assert "Application Passwords" in password["help"]
    assert password["helpUrl"].startswith("https://")
    assert items["devto"]["credentialFields"][0]["helpUrl"] == "https://dev.to/settings/extensions"
