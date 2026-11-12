from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import AsyncClient
from tests.fakes.safety_core import SafetyHarness
from tests.integration.media_support import MediaApi
from tests.integration.safety_support import database_service, purge_safety_data
from tests.integration.test_auth import csrf

from motionile.core.ids import new_id
from motionile.engine.safety import SubjectType, TextSubject
from motionile.engine.safety.injection.fake import AMBIGUOUS_MARKER
from motionile.modules.safety import safety_admin_router

BASE = "/v1/admin/safety"


@pytest.fixture
async def safety_api(media_api: MediaApi) -> AsyncIterator[MediaApi]:
    media_api.app.include_router(safety_admin_router, prefix="/v1")
    yield media_api
    await purge_safety_data(media_api.database, [media_api.primary_id, media_api.other_id])


@pytest.fixture
async def reviewer(safety_api: MediaApi) -> AsyncClient:
    await safety_api.grant_permissions(safety_api.other_id, "safety_review", "safety.review")
    return safety_api.other


async def held_memory(api: MediaApi) -> UUID:
    service = database_service(SafetyHarness(), api.resources)
    verdict = await service.check_text(
        TextSubject(SubjectType.MEMORY, f"Remember my style {AMBIGUOUS_MARKER}", api.primary_id, subject_id=new_id())
    )
    assert verdict.review_id is not None
    return verdict.review_id


async def test_the_safety_admin_needs_its_permissions(safety_api: MediaApi) -> None:
    primary = safety_api.primary

    responses = [
        await primary.get(f"{BASE}/reviews"),
        await primary.get(f"{BASE}/statistics"),
        await primary.get(f"{BASE}/settings"),
        await primary.post(f"{BASE}/reviews/{new_id()}/approve", headers=csrf(primary)),
    ]

    assert [response.status_code for response in responses] == [403] * 4
    assert (await safety_api.anonymous.get(f"{BASE}/reviews")).status_code == 401


async def test_a_reviewer_lists_reads_and_approves_a_review(safety_api: MediaApi, reviewer: AsyncClient) -> None:
    review_id = await held_memory(safety_api)

    listing = await reviewer.get(f"{BASE}/reviews", params={"status": "open", "subjectType": "memory"})
    detail = await reviewer.get(f"{BASE}/reviews/{review_id}")
    without_csrf = await reviewer.post(f"{BASE}/reviews/{review_id}/approve")
    approved = await reviewer.post(
        f"{BASE}/reviews/{review_id}/approve", json={"notes": "Harmless"}, headers=csrf(reviewer)
    )
    rejected = await reviewer.post(f"{BASE}/reviews/{review_id}/reject", headers=csrf(reviewer))

    assert listing.status_code == 200, listing.text
    assert [item["id"] for item in listing.json()["items"]] == [str(review_id)]
    body = detail.json()
    assert body["check"] == "injection"
    assert body["excerpt"].startswith("Remember my style")
    assert body["user"]["flaggedLast90Days"] == 1
    assert without_csrf.status_code == 403
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "safety_review_already_resolved"


async def test_unknown_reviews_and_bad_filters_are_problems(reviewer: AsyncClient) -> None:
    missing = await reviewer.get(f"{BASE}/reviews/{new_id()}")
    invalid = await reviewer.get(f"{BASE}/reviews", params={"check": "telepathy"})
    statistics = await reviewer.get(f"{BASE}/statistics", params={"days": 91})

    assert missing.status_code == 404
    assert missing.json()["code"] == "safety_review_not_found"
    assert invalid.status_code == 422
    assert statistics.status_code == 422


async def test_statistics_are_counted_for_reviewers(safety_api: MediaApi, reviewer: AsyncClient) -> None:
    await held_memory(safety_api)

    response = await reviewer.get(f"{BASE}/statistics", params={"days": 1})

    assert response.status_code == 200, response.text
    assert response.json()["openReviews"] >= 1


async def test_settings_need_safety_settings_and_take_versioned_updates(safety_api: MediaApi) -> None:
    await safety_api.grant_permissions(safety_api.other_id, "safety_settings", "safety.settings")
    editor = safety_api.other

    current = await editor.get(f"{BASE}/settings")
    assert current.status_code == 200, current.text
    version = current.json()["versions"]["injectionThresholdMilli"]
    update = await editor.patch(
        f"{BASE}/settings",
        json={"injectionThresholdMilli": {"value": 950, "version": version}},
        headers=csrf(editor),
    )
    stale = await editor.patch(
        f"{BASE}/settings",
        json={"injectionThresholdMilli": {"value": 900, "version": version}},
        headers=csrf(editor),
    )
    empty = await editor.patch(f"{BASE}/settings", json={}, headers=csrf(editor))
    extra = await editor.patch(f"{BASE}/settings", json={"surprise": 1}, headers=csrf(editor))

    assert update.status_code == 200, update.text
    assert update.json()["injectionThresholdMilli"] == 950
    assert stale.status_code == 409
    assert empty.status_code == 422
    assert extra.status_code == 422
    assert current.json()["providers"]["moderation"] == "fake"
    assert current.json()["lockedChecks"] == []
