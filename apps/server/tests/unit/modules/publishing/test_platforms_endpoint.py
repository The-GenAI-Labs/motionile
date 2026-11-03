import json
from collections.abc import AsyncIterator, Callable
from datetime import date
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from httpx import ASGITransport, AsyncClient
from tests.fakes.publications import PublicationRig, make_rig
from tests.fakes.publishing import USER

from motionile.core.errors import register_exception_handlers
from motionile.core.openapi import operation_id
from motionile.modules.auth import enforce_csrf
from motionile.modules.media import Aspect
from motionile.modules.publishing import publishing_platforms_router
from motionile.modules.publishing.dependencies import get_current_user_id
from motionile.modules.publishing.domain import CountingMethod, Platform
from motionile.modules.publishing.platform_catalog import PlatformCatalog
from motionile.modules.publishing.providers.fake import register_fake_provider
from motionile.modules.publishing.publication_dependencies import get_platform_catalog


def catalog_for(rig: PublicationRig) -> PlatformCatalog:
    return PlatformCatalog(rig.world.transaction, rig.world.publication_store, rig.harness.registry, rig.harness.gate)


def noop() -> None:
    return None


@pytest.fixture
async def rig() -> PublicationRig:
    built = make_rig((Platform.YOUTUBE, Platform.DEVTO))
    built.world.specs["youtube"].metadata_ = {"sourceUrls": ["https://example.com"], "verifiedOn": "2026-11-02"}
    return built


@pytest.fixture
async def client(rig: PublicationRig) -> AsyncIterator[AsyncClient]:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(publishing_platforms_router, prefix="/v1")
    app.dependency_overrides[get_platform_catalog] = lambda: catalog_for(rig)
    app.dependency_overrides[get_current_user_id] = lambda: USER
    for route in publishing_platforms_router.routes:
        assert isinstance(route, APIRoute)
        for sub in route.dependant.dependencies:
            if getattr(sub.call, "__name__", "").startswith("rate_limit_") or sub.call is enforce_csrf:
                app.dependency_overrides[cast("Callable[..., Any]", sub.call)] = noop
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


async def test_every_platform_is_listed_with_its_real_availability(rig: PublicationRig) -> None:
    listing = await catalog_for(rig).list_platforms(USER)

    by_platform = {item.platform: item for item in listing.items}
    assert set(by_platform) == set(Platform)
    assert by_platform[Platform.YOUTUBE].available
    assert by_platform[Platform.DEVTO].available
    assert not by_platform[Platform.TIKTOK].available
    assert by_platform[Platform.YOUTUBE].connection == "oauth"
    assert by_platform[Platform.DEVTO].connection == "key"
    assert by_platform[Platform.YOUTUBE].verified_on == date(2026, 11, 2)
    assert by_platform[Platform.TIKTOK].verified_on is None
    assert by_platform[Platform.YOUTUBE].variants == ["default"]
    assert not by_platform[Platform.YOUTUBE].selects_account


async def test_the_listing_exposes_the_limits_stored_in_the_specs(rig: PublicationRig) -> None:
    rig.world.specs["youtube"].caption_max_chars = 4_321
    rig.world.specs["youtube"].hashtag_max = 12
    rig.world.specs["youtube"].counting_method = "bytes"
    rig.world.specs["youtube"].required_settings = ["privacy_status"]
    rig.world.specs["youtube"].min_duration_ms = 1_000

    listing = await catalog_for(rig).list_platforms(USER)

    youtube = next(item for item in listing.items if item.platform is Platform.YOUTUBE)
    assert youtube.aspects == [Aspect.LANDSCAPE, Aspect.PORTRAIT]
    assert youtube.caption_max_chars == 4_321
    assert youtube.title_max_chars == 100
    assert youtube.hashtag_max == 12
    assert youtube.counting_method is CountingMethod.BYTES
    assert youtube.required_settings == ["privacy_status"]
    assert youtube.min_duration_ms == 1_000
    assert youtube.max_duration_ms == 120_000
    assert youtube.max_size_bytes == 1_000_000_000


async def test_a_platform_without_a_spec_row_lists_no_limits(rig: PublicationRig) -> None:
    listing = await catalog_for(rig).list_platforms(USER)

    tiktok = next(item for item in listing.items if item.platform is Platform.TIKTOK)
    assert tiktok.aspects == []
    assert tiktok.caption_max_chars is None
    assert tiktok.counting_method is None
    assert tiktok.required_settings == []


async def test_a_disabled_spec_or_a_flag_that_is_off_makes_the_platform_unavailable(rig: PublicationRig) -> None:
    rig.world.specs["youtube"].is_enabled = False
    rig.harness.gate.enabled.discard(Platform.DEVTO.flag_key)

    unavailable = {item.platform for item in (await catalog_for(rig).list_platforms(USER)).items if not item.available}

    assert {Platform.YOUTUBE, Platform.DEVTO} <= unavailable


async def test_the_global_flag_switches_every_platform_off(rig: PublicationRig) -> None:
    rig.harness.gate.enabled.discard("publishing.enabled")

    listing = await catalog_for(rig).list_platforms(USER)

    assert not any(item.available for item in listing.items)


async def test_a_platform_that_selects_an_account_says_so(rig: PublicationRig) -> None:
    rig.script.selects_account = True
    register_fake_provider(rig.harness.registry, Platform.YOUTUBE, rig.script)

    listing = await catalog_for(rig).list_platforms(USER)

    assert next(item for item in listing.items if item.platform is Platform.YOUTUBE).selects_account


async def test_the_route_is_get_platforms_with_camel_case_and_no_secrets(client: AsyncClient) -> None:
    route = next(
        item
        for item in publishing_platforms_router.routes
        if isinstance(item, APIRoute) and item.path.endswith("platforms")
    )
    response = await client.get("/v1/publishing/platforms")

    assert operation_id(route) == "publishing_list_platforms"
    assert route.status_code == 200
    assert route.response_model is not None
    assert response.status_code == 200
    first = response.json()["items"][0]
    assert set(first) == {
        "platform",
        "displayName",
        "available",
        "kind",
        "connection",
        "variants",
        "selectsAccount",
        "verifiedOn",
        "aspects",
        "minDurationMs",
        "maxDurationMs",
        "maxSizeBytes",
        "captionMaxChars",
        "titleMaxChars",
        "hashtagMax",
        "countingMethod",
        "requiredSettings",
    }
    assert "client" not in json.dumps(response.json()).lower()
