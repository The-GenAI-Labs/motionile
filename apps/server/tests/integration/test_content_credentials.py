from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from tests.integration.engine.render.support import resolve_tools
from tests.integration.media_support import MediaApi
from tests.integration.render_support import ChaosStorage, FakeVoiceLookup, RenderBed, scalar

from motionile.core.config import AppEnv, AppSettings, ProvenanceSettings, ProvidersMode, RenderSettings, Settings
from motionile.core.ids import new_id
from motionile.engine.ffmpeg import FfmpegTools
from motionile.engine.provenance import AiDisclosure
from motionile.engine.provenance.manifest import DigitalSourceType, IngredientMetadataKey
from motionile.engine.provenance.verify import Expectation, moov_before_mdat, top_level_boxes, verify_file_sync
from motionile.modules.media import MediaService, delivery_for, render_commands_for, render_pipeline_for
from motionile.modules.media.dependencies import get_media_service
from motionile.modules.media.models import Asset
from motionile.modules.media.pipeline.toolchain import build_toolchain
from motionile.modules.media.provenance_signing import content_signer_for
from motionile.modules.media.renditions import render_disclosure, scene_media_ingredients

COMPOSITE = DigitalSourceType.COMPOSITE_SYNTHETIC
SHA = bytes(32)


async def make_user(session: AsyncSession) -> UUID:
    user_id = new_id()
    await session.execute(text("INSERT INTO users (id, name, status) VALUES (:id, 'Test', 'active')"), {"id": user_id})
    return user_id


def asset(owner: UUID, kind: str, content_type: str, provenance: dict[str, Any] | None = None) -> Asset:
    identifier = new_id()
    return Asset(
        id=identifier,
        owner_user_id=owner,
        kind=kind,
        storage_key=f"media/u/{owner}/scene-media/{identifier}/16x9.webp",
        content_type=content_type,
        size_bytes=10,
        sha256=SHA,
        status="ready",
        metadata_={},
        provenance_source=provenance["source"] if provenance else None,
        provenance=provenance,
    )


GENERATED = {
    "source": "generated",
    "provider": "openai",
    "model": "gpt-image-2.5-flare-2026-09-08",
    "promptSha256": "a" * 64,
    "photographic": True,
}
STOCK = {
    "source": "stock",
    "provider": "pexels",
    "stockId": "12345",
    "pageUrl": "https://www.pexels.com/photo/12345/",
    "licenseName": "Pexels License",
    "licenseUrl": "https://www.pexels.com/license/",
    "authorName": "A Photographer",
    "authorUrl": "https://www.pexels.com/@photographer",
}


async def test_scene_media_ingredients_are_owner_scoped_and_use_the_original(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    owner, other = await make_user(session), await make_user(session)
    original = asset(owner, "media_original", "image/png")
    generated = asset(owner, "scene_image", "image/webp", {**GENERATED, "originalAssetId": str(original.id)})
    stock = asset(owner, "scene_image", "image/jpeg", STOCK)
    foreign = asset(other, "scene_image", "image/webp", STOCK)
    session.add_all([original, generated, stock, foreign])
    await session.flush()

    sources = await scene_media_ingredients(session, owner, [generated.id, stock.id, foreign.id, generated.id])

    assert [source.ingredient.label for source in sources] == ["scene-media-1", "scene-media-2"]
    first, second = sources
    assert first.storage_key == original.storage_key
    assert first.ingredient.media_type == "image/png"
    assert first.ingredient.generated
    assert first.photographic_generated
    assert not second.ingredient.generated
    assert second.ingredient.metadata[IngredientMetadataKey.LICENSE_NAME] == "Pexels License"
    assert render_disclosure(sources, cloned_voice=False) is AiDisclosure.REALISTIC_SYNTHETIC


@pytest.fixture
def settings(settings: Settings, tmp_path_factory: pytest.TempPathFactory) -> Settings:
    return settings.model_copy(
        update={
            "app": AppSettings(env=AppEnv.CI, providers_mode=ProvidersMode.FAKE),
            "render": RenderSettings(
                work_directory=tmp_path_factory.mktemp("cc"),
                x264_preset="veryfast",
                chunk_seconds=2,
                page_load_timeout_seconds=30,
                ready_timeout_seconds=30,
                frame_timeout_seconds=20,
                min_free_disk_mb=1,
            ),
            "provenance": ProvenanceSettings(enabled=True),
        }
    )


@pytest.fixture(scope="session")
def tools() -> FfmpegTools:
    found = resolve_tools()
    if found is None:
        pytest.skip("ffmpeg and ffprobe are not available; set RENDER_FFMPEG_PATH and RENDER_FFPROBE_PATH")
    return found


@pytest.fixture
async def bed(media_api: MediaApi, tools: FfmpegTools, settings: Settings) -> AsyncIterator[RenderBed]:
    resources = media_api.resources
    chaos = ChaosStorage(resources.storage)
    resources.storage = chaos
    dispatched: list[UUID] = []
    service = MediaService(
        delivery_for(resources),
        commands=render_commands_for(resources, lambda _session, render_id: dispatched.append(render_id)),
    )
    media_api.app.dependency_overrides[get_media_service] = lambda: service
    media_api.app.state.voice_lookup = FakeVoiceLookup()
    await media_api.grant_permissions(media_api.primary_id, "cc", "render.testbed")
    pipeline = render_pipeline_for(resources, lambda fps: build_toolchain(settings, fps))
    work = settings.render.work_directory
    assert work is not None
    yield RenderBed(media_api, service, pipeline, chaos, tools, work, dispatched)
    media_api.app.dependency_overrides.pop(get_media_service, None)


@pytest.mark.slow
async def test_a_real_render_carries_verified_content_credentials(
    bed: RenderBed, settings: Settings, tmp_path: Path
) -> None:
    created = await bed.post_golden("responsive-scene", aspects=["16:9", "9:16"])
    assert created.status_code == 202, created.text
    render_id = UUID(created.json()["id"])

    await bed.completed(render_id)

    signer = content_signer_for(settings)
    assert signer is not None
    expected = Expectation(COMPOSITE, 0, AiDisclosure.AI_ASSISTED)
    owner = bed.api.primary_id
    for slug in ("16x9", "9x16"):
        base = f"media/u/{owner}/renders/{render_id}"
        video = await bed.download(f"{base}/{slug}.mp4", tmp_path / f"{slug}.mp4")
        assert verify_file_sync(video, "video/mp4", signer.trust, expected).ok
        assert moov_before_mdat(top_level_boxes(video))
        for name, media_type in ((f"poster-{slug}.webp", "image/webp"), (f"poster-{slug}.jpg", "image/jpeg")):
            poster = await bed.download(f"{base}/{name}", tmp_path / name)
            assert verify_file_sync(poster, media_type, signer.trust, expected).ok
    verified = await scalar(
        bed.api,
        "SELECT count(*) FROM renditions WHERE render_id = :id AND c2pa_status = 'verified' "
        "AND c2pa_trust = 'trusted' AND octet_length(c2pa_manifest_sha256) = 32",
        id=render_id,
    )
    assert verified == 2
