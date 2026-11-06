from typing import cast

import pytest
from fastapi import Response
from fastapi.routing import APIRoute
from tests.fakes.skills import InMemorySkillCatalog
from tests.unit.engine.ai.skills.support import library
from tests.unit.engine.ai.support import call_context
from tests.unit.modules.skills.test_routes import dependency_calls

from motionile.core.openapi import operation_id
from motionile.core.resources import Resources
from motionile.engine.ai.formats import FORMAT_SLUGS
from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.modules.access import RequirePermission
from motionile.modules.skills import formats_router as formats_module
from motionile.modules.skills.format_schemas import FormatListView


def only_route() -> APIRoute:
    (route,) = formats_module.formats_router.routes
    assert isinstance(route, APIRoute)
    return route


async def listed(monkeypatch: pytest.MonkeyPatch, unavailable: set[str]) -> tuple[FormatListView, Response]:
    catalog = await InMemorySkillCatalog.build(library(), FakeEmbedder(), call_context())
    catalog.unavailable.update(unavailable)

    def build(resources: Resources) -> InMemorySkillCatalog:
        del resources
        return catalog

    monkeypatch.setattr(formats_module, "build_skill_catalog", build)
    response = Response()
    view = await formats_module.list_formats(cast("Resources", object()), response)
    return view, response


def test_the_route_is_public_cached_and_rate_limited_by_the_catalog_policy() -> None:
    route = only_route()
    calls = dependency_calls(route.dependant)
    names = {getattr(call, "__name__", "") for call in calls}

    assert route.path == "/formats"
    assert route.methods == {"GET"}
    assert operation_id(route) == "formats_list_formats"
    assert route.status_code == 200
    assert route.response_model is FormatListView
    assert route.summary
    assert formats_module.formats_router.tags == ["formats"]
    assert "rate_limit_catalog_read" in names
    assert not any(isinstance(call, RequirePermission) for call in calls)
    assert not any("principal" in name for name in names)


async def test_every_enabled_format_is_listed_in_the_documented_order(monkeypatch: pytest.MonkeyPatch) -> None:
    view, response = await listed(monkeypatch, set())

    assert [item.slug for item in view.items] == list(FORMAT_SLUGS)
    assert view.default_video_type == "educational-explainer"
    assert [item.slug for item in view.items if item.is_default] == ["educational-explainer"]
    assert response.headers["Cache-Control"] == "public, max-age=300"
    promo = next(item for item in view.items if item.slug == "promo-ad")
    assert promo.model_dump(by_alias=True) == {
        "slug": "promo-ad",
        "title": "Promo ad",
        "description": promo.description,
        "durationPresetsS": [15, 20, 30],
        "defaultAspects": ["9:16", "1:1"],
        "fieldsKind": "product",
        "promotional": True,
        "hookWindowMs": 2000,
        "singleCta": True,
        "numberedSteps": False,
        "maxMediaRequests": 4,
        "exampleThumbnail": "/images/formats/promo-ad.webp",
        "isDefault": False,
    }


async def test_a_disabled_format_is_not_listed(monkeypatch: pytest.MonkeyPatch) -> None:
    view, _ = await listed(monkeypatch, {"quote-card", "data-story"})

    assert {item.slug for item in view.items} == set(FORMAT_SLUGS) - {"quote-card", "data-story"}


async def test_no_skill_body_reaches_the_listing(monkeypatch: pytest.MonkeyPatch) -> None:
    view, _ = await listed(monkeypatch, set())
    serialized = view.model_dump_json(by_alias=True)

    for document in library():
        if document.is_format:
            assert document.body[:200] not in serialized
            assert "## Honesty" not in serialized
