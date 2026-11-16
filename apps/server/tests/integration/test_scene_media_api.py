import io
import json
from collections.abc import AsyncIterator
from typing import cast
from uuid import UUID

import pytest
from httpx import AsyncClient, Response
from PIL import Image
from sqlalchemy import text
from tests.fakes.generation import job_options
from tests.integration.media_support import MediaApi
from tests.integration.test_auth import csrf
from tests.unit.engine.media.support import media_request
from tests.unit.modules.generation.support import storyboard_content

from motionile.core.ids import new_id
from motionile.engine.media import AssetProvenance, MediaSource, SceneAssetRef
from motionile.engine.media.resolve import MediaJob, MediaResolver, ResolvedMedia
from motionile.engine.media.screening import clean_screen
from motionile.modules.media.media_usage_router import media_usage_router
from motionile.modules.media.scene_media_repository import SqlSceneMediaRepository
from motionile.modules.media.scene_media_router import scene_media_router
from motionile.modules.media.scene_media_service import SceneScope, scene_media_service_for
from motionile.modules.media.scene_upload import scene_upload_router
from motionile.modules.media.stock_router import stock_router

STOCK = "/v1/media/stock"
UPLOADS = "/v1/media/scene-uploads"
USAGE = "/v1/admin/media/usage"
SCENE_UPLOAD_LIMIT = "media.scene_upload_max_bytes"
EICAR_PARTS = ("X5O!P%@AP[4\\PZX54(P^)7CC)7}$", "EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*")


@pytest.fixture
async def scene_api(media_api: MediaApi) -> AsyncIterator[MediaApi]:
    for router in (scene_media_router, stock_router, scene_upload_router, media_usage_router):
        media_api.app.include_router(router, prefix="/v1")
    yield media_api
    async with media_api.database.transaction() as session:
        await session.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        await session.execute(
            text("DELETE FROM jobs WHERE user_id = ANY(:users)"), {"users": [media_api.primary_id, media_api.other_id]}
        )
        await session.execute(
            text("DELETE FROM usage_records WHERE user_id = ANY(:users) AND idempotency_key LIKE 'media-%'"),
            {"users": [media_api.primary_id, media_api.other_id]},
        )


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (480, 320), (20, 140, 90)).save(buffer, format="PNG")
    return buffer.getvalue()


async def upload(client: AsyncClient, data: bytes, attested: str | None = "true") -> Response:
    fields = {"rightsAttested": attested} if attested is not None else {}
    return await client.put(
        UPLOADS, files={"file": ("scene.png", data, "image/png")}, data=fields, headers=csrf(client)
    )


async def seed_scene(api: MediaApi, owner: UUID) -> tuple[UUID, UUID]:
    job_id, storyboard_id, scene_id = new_id(), new_id(), new_id()
    options = json.dumps(job_options().model_dump(mode="json", by_alias=True))
    async with api.database.transaction() as session:
        await session.execute(
            text(
                "INSERT INTO jobs (id, user_id, source, query, options, status, credits_estimated, credits_reserved) "
                "VALUES (:id, :user, 'query', 'How do tides work?', CAST(:options AS jsonb), 'generating', 10, 10)"
            ),
            {"id": job_id, "user": owner, "options": options},
        )
        await session.execute(
            text(
                "INSERT INTO storyboards (id, job_id, version, origin, content) "
                "VALUES (:id, :job, 1, 'planner', CAST(:content AS jsonb))"
            ),
            {"id": storyboard_id, "job": job_id, "content": json.dumps(storyboard_content())},
        )
        await session.execute(
            text(
                "INSERT INTO scenes (id, storyboard_id, scene_key, position, narration, visual_brief, "
                "target_duration_ms) VALUES (:id, :storyboard, 'scene-0', 0, 'Tides rise.', 'Waves', 5000)"
            ),
            {"id": scene_id, "storyboard": storyboard_id},
        )
    return job_id, scene_id


async def test_stock_search_returns_items_with_attribution_links(scene_api: MediaApi) -> None:
    response = await scene_api.primary.get(f"{STOCK}/search", params={"q": "mountain lake", "kind": "photo"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["items"]
    assert {link["text"] for link in body["attributionLinks"]} == {
        "Images and videos from Pixabay",
        "Photos provided by Pexels",
    }
    assert body["items"][0]["licenseName"].startswith("Pixabay Content License")
    async with scene_api.database.transaction() as session:
        searches = await session.scalar(
            text("SELECT count(*) FROM usage_records WHERE user_id = :u AND idempotency_key LIKE 'media-search:%'"),
            {"u": scene_api.primary_id},
        )
    assert searches is not None
    assert int(searches) >= 1


async def test_brand_and_unsafe_queries_are_refused(scene_api: MediaApi) -> None:
    brand = await scene_api.primary.get(f"{STOCK}/search", params={"q": "nike logo"})
    unsafe = await scene_api.primary.get(f"{STOCK}/search", params={"q": "mo-fake-moderation:violence:999 city"})

    assert brand.status_code == 422
    assert brand.json()["code"] == "policy_likeness"
    assert unsafe.status_code == 422
    assert (await scene_api.anonymous.get(f"{STOCK}/search", params={"q": "lake"})).status_code == 401


async def test_a_stock_item_is_resolved_or_not_found(scene_api: MediaApi) -> None:
    client = scene_api.primary
    found = await client.post(f"{STOCK}/resolve", json={"provider": "pexels", "stockId": "12345"}, headers=csrf(client))
    missing = await client.post(f"{STOCK}/resolve", json={"provider": "pexels", "stockId": "abc"}, headers=csrf(client))

    assert found.status_code == 200, found.text
    assert found.json()["item"]["stockId"] == "12345"
    assert missing.status_code == 404
    assert missing.json()["code"] == "stock_item_not_found"


async def test_scene_uploads_need_a_rights_attestation_and_are_stored_privately(scene_api: MediaApi) -> None:
    client = scene_api.primary

    refused = await upload(client, png(), attested=None)
    stored = await upload(client, png())

    assert refused.status_code == 422
    assert refused.json()["code"] == "rights_attestation_required"
    assert stored.status_code == 201, stored.text
    body = stored.json()
    assert set(body["variants"]) == {"16:9", "9:16", "1:1"}
    async with scene_api.database.transaction() as session:
        kinds = (
            await session.execute(
                text("SELECT kind, provenance_source FROM assets WHERE owner_user_id = :u ORDER BY kind"),
                {"u": scene_api.primary_id},
            )
        ).all()
    assert [(row.kind, row.provenance_source) for row in kinds].count(("scene_image", "user_upload")) == 3
    assert ("media_original", "user_upload") in [(row.kind, row.provenance_source) for row in kinds]


async def set_scene_upload_limit(api: MediaApi, limit: int | None) -> None:
    async with api.database.transaction() as session:
        if limit is None:
            await session.execute(text("DELETE FROM system_settings WHERE key = :key"), {"key": SCENE_UPLOAD_LIMIT})
        else:
            await session.execute(
                text(
                    "INSERT INTO system_settings (key, value, version) VALUES (:key, CAST(:value AS jsonb), 1) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
                ),
                {"key": SCENE_UPLOAD_LIMIT, "value": json.dumps(limit)},
            )
    store = api.resources.redis_store
    await store.delete(store.keys.key("platform.setting", SCENE_UPLOAD_LIMIT))


async def test_the_scene_upload_cap_is_read_from_the_runtime_setting(scene_api: MediaApi) -> None:
    image = png()
    await set_scene_upload_limit(scene_api, 1024 * 1024)
    try:
        within = await upload(scene_api.primary, image)
        too_big = await upload(scene_api.primary, image + b"\x00" * (1024 * 1024))
    finally:
        await set_scene_upload_limit(scene_api, None)

    assert within.status_code == 201, within.text
    assert too_big.status_code == 413
    assert too_big.json()["code"] == "scene_upload_too_large"


async def test_malware_is_caught_before_the_image_is_parsed(scene_api: MediaApi) -> None:
    response = await upload(scene_api.primary, "".join(EICAR_PARTS).encode("ascii"))

    assert response.status_code == 422
    assert response.json()["code"] == "upload_malware_detected"


async def test_job_media_lists_resolved_media_for_its_owner_only(scene_api: MediaApi) -> None:
    job_id, scene_id = await seed_scene(scene_api, scene_api.primary_id)
    service = scene_media_service_for(scene_api.resources)
    upload_response = await upload(scene_api.primary, png())
    upload_body = upload_response.json()
    asset_id = UUID(upload_body["assetId"])
    provenance = AssetProvenance(
        source=MediaSource.STOCK,
        provider="pixabay",
        stock_id="7",
        page_url="https://pixabay.com/photos/7/",
        license_name="Pixabay Content License (Terms 2026-10-20)",
        license_url="https://pixabay.com/service/license-summary/",
        attribution_text="Image by A from Pixabay",
        screening=clean_screen(),
    )
    async with scene_api.database.transaction() as session:
        await SqlSceneMediaRepository(session).set_provenance(
            scene_api.primary_id, asset_id, "stock", provenance.model_dump(mode="json", by_alias=True)
        )
    reference = SceneAssetRef(
        asset_id=asset_id,
        kind="image",
        role="photo",
        alt_text="Waves",
        variants={key: UUID(value) for key, value in upload_body["variants"].items()},
    )

    class Resolved:
        async def resolve(self, request: object, job: MediaJob) -> ResolvedMedia:
            del request, job
            return ResolvedMedia("m1", MediaSource.STOCK, reference, provenance, provenance.attribution_text, 0, 0)

    job = MediaJob(scene_api.primary_id, job_id, "scene-0", 5_000, "itest")
    scope = SceneScope(scene_api.primary_id, job_id, scene_id, "scene-0")
    await service.resolve_scene(scope, [media_request(role="photo")], job, cast("MediaResolver", Resolved()))

    own = await scene_api.primary.get(f"/v1/jobs/{job_id}/media")
    other = await scene_api.other.get(f"/v1/jobs/{job_id}/media")

    assert own.status_code == 200, own.text
    body = own.json()
    assert body["credits"] == ["Image by A from Pixabay"]
    assert body["items"][0]["status"] == "ready"
    assert body["items"][0]["sceneId"] == "scene-0"
    assert other.status_code == 404
    assert len(await service.ready_assets(scene_api.primary_id, job_id)) == 1


async def test_media_usage_needs_its_own_permission_and_no_longer_the_jobs_one(scene_api: MediaApi) -> None:
    denied = await scene_api.primary.get(USAGE)
    await scene_api.grant_permissions(scene_api.primary_id, "media_usage_jobs", "jobs.read_all")
    jobs_only = await scene_api.primary.get(USAGE)
    await scene_api.grant_permissions(scene_api.primary_id, "media_usage", "media.usage.read")
    allowed = await scene_api.primary.get(USAGE, params={"days": 7})

    assert denied.status_code == 403
    assert jobs_only.status_code == 403
    assert allowed.status_code == 200, allowed.text
    assert set(allowed.json()) >= {"since", "rows", "generatedImages", "stockSearches", "costMicrosUsd"}


async def insert_usage(api: MediaApi, job_id: UUID, key: str, provider: str, cost: int) -> None:
    async with api.database.transaction() as session:
        await session.execute(
            text(
                "INSERT INTO usage_records (id, user_id, job_id, stage, provider, model, cost_micros_usd, "
                "idempotency_key) VALUES (:id, :user, :job, 'media', :provider, 'm', :cost, :key)"
            ),
            {"id": new_id(), "user": api.primary_id, "job": job_id, "provider": provider, "cost": cost, "key": key},
        )


async def test_generated_images_are_counted_for_charging_and_usage(scene_api: MediaApi) -> None:
    job_id, _ = await seed_scene(scene_api, scene_api.primary_id)
    await insert_usage(scene_api, job_id, "media-image:" + "a" * 64, "openai", 41_000)
    await insert_usage(scene_api, job_id, "media-image:" + "b" * 64, "openai", 39_000)
    await insert_usage(scene_api, job_id, "media-image-blocked:" + "c" * 64, "openai", 0)
    await insert_usage(scene_api, job_id, "media-search:" + "d" * 64, "pixabay", 0)
    service = scene_media_service_for(scene_api.resources)
    await scene_api.grant_permissions(scene_api.primary_id, "media_usage_count", "media.usage.read")

    count = await service.generated_images(scene_api.primary_id, job_id)
    usage = (await scene_api.primary.get(USAGE, params={"days": 1})).json()

    assert count == 2
    rows = {(row["provider"], row["kind"]): (row["count"], row["costMicrosUsd"]) for row in usage["rows"]}
    assert rows[("openai", "generated_image")] == (2, 80_000)
    assert rows[("pixabay", "stock_search")][0] >= 1
