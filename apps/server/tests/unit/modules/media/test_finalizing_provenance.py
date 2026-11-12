from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.provenance import self_signed_key, tiny_image, tiny_mp4
from tests.fakes.render_jobs import FakeToolchain
from tests.fakes.settings import deployed_settings, make_settings
from tests.fakes.storage import StoredObject
from tests.unit.modules.media.render_support import MUSIC_KEY, VOICE, Rig, build_rig, render_options, request_options
from tests.unit.modules.media.support import USER_A

from motionile.core.clock import SystemClock
from motionile.core.config import AppEnv, ProvenanceSettings, Settings
from motionile.engine.media import SceneAssetRef
from motionile.engine.provenance import AiDisclosure
from motionile.engine.provenance.manifest import DigitalSourceType
from motionile.engine.provenance.trust import TrustPolicy
from motionile.engine.provenance.verify import Expectation, TrustLevel, verify_file_sync
from motionile.engine.render.thumbnails import PosterFiles, encode_posters
from motionile.modules.media.domain import RenderStage
from motionile.modules.media.pipeline import RenderPipeline
from motionile.modules.media.pipeline.ports import AssembleJob, PosterJob
from motionile.modules.media.pipeline.stages import build_stages
from motionile.modules.media.pipeline.stages.finalizing import (
    FinalizingStage,
    SignerFactory,
    scene_asset_ids,
    uses_cloned_voice,
)
from motionile.modules.media.provenance_signing import ContentSigner, content_signer_for, development_chain
from motionile.modules.media.provenance_tasks import report_certificate_expiry
from motionile.modules.media.render_options import stored_options
from motionile.modules.media.renditions import IngredientSource

COMPOSITE = DigitalSourceType.COMPOSITE_SYNTHETIC
ASSISTED_VIDEO = Expectation(COMPOSITE, 0, AiDisclosure.AI_ASSISTED)


@dataclass
class MediaToolchain(FakeToolchain):
    async def assemble(self, job: AssembleJob) -> Path:
        output = await super().assemble(job)
        output.write_bytes(tiny_mp4())
        return output

    async def posters(self, job: PosterJob) -> PosterFiles:
        files = await super().posters(job)
        encoded = encode_posters(tiny_image("PNG"))
        files.webp.write_bytes(encoded.webp)
        files.jpeg.write_bytes(encoded.jpeg)
        return files


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return build_rig(tmp_path / "work", provenance=True, toolchain=MediaToolchain())


def signer_of(rig: Rig) -> ContentSigner:
    signer = content_signer_for(rig.deps.settings)
    assert signer is not None
    return signer


def stored(rig: Rig, key: str, directory: Path) -> Path:
    path = directory / key.replace("/", "_")
    path.write_bytes(rig.storage.objects[key].data)
    return path


def pipeline_with(rig: Rig, signer_for: SignerFactory) -> RenderPipeline:
    stages = build_stages(rig.deps)
    stages[RenderStage.FINALIZING] = FinalizingStage(rig.deps, signer_for=signer_for)
    return RenderPipeline(rig.deps, stages)


async def test_every_rendition_and_poster_is_signed_and_verified(rig: Rig, tmp_path: Path) -> None:
    render_id = await rig.queue_render()

    await rig.pipeline.run(render_id)

    render = rig.render(render_id)
    assert render.status == "completed"
    renditions = list(rig.world.renditions.values())
    assert {item.aspect for item in renditions} == {"16:9", "9:16"}
    for item in renditions:
        assert item.c2pa_status == "verified"
        assert item.c2pa_trust == TrustLevel.TRUSTED.value
        assert item.c2pa_manifest_sha256 is not None
        assert len(item.c2pa_manifest_sha256) == 32
        assert item.c2pa_signed_at is not None
    signed = render.checkpoints[RenderStage.FINALIZING.value]["signed"]
    assert set(signed) == {"16x9", "9x16"}
    assert set(signed["16x9"]) == {"key", "manifestSha256", "certSerial"}
    trust = signer_of(rig).trust
    base = f"media/u/{USER_A}/renders/{render_id}"
    assert verify_file_sync(stored(rig, f"{base}/16x9.mp4", tmp_path), "video/mp4", trust, ASSISTED_VIDEO).ok
    for name, media_type in (("poster-9x16.webp", "image/webp"), ("poster-9x16.jpg", "image/jpeg")):
        path = stored(rig, f"{base}/{name}", tmp_path)
        assert verify_file_sync(path, media_type, trust, ASSISTED_VIDEO).ok
        assert COMPOSITE.value.encode() in path.read_bytes()


async def test_the_licensed_music_track_is_an_ingredient(rig: Rig, tmp_path: Path) -> None:
    track = rig.add_track()
    previous = rig.storage.objects[MUSIC_KEY]
    rig.storage.objects[MUSIC_KEY] = StoredObject(tiny_mp4(), "video/mp4", {}, previous.last_modified)
    render_id = await rig.queue_render(render_options(musicTrackId=str(track.id)))

    await rig.pipeline.run(render_id)

    path = stored(rig, f"media/u/{USER_A}/renders/{render_id}/16x9.mp4", tmp_path)
    expected = Expectation(COMPOSITE, 1, AiDisclosure.AI_ASSISTED)
    assert verify_file_sync(path, "video/mp4", signer_of(rig).trust, expected).ok
    contents = path.read_bytes()
    assert b"com.motionile.licenseName" in contents
    assert str(track.id).encode() in contents


async def test_a_retry_reuses_the_signed_outputs(rig: Rig) -> None:
    render_id = await rig.queue_render()
    rig.storage.fail_on = "signed/9x16.json"

    with pytest.raises(ConnectionError):
        await rig.pipeline.run(render_id)

    first = [key for key in rig.storage.puts if "/signed/16x9" in key]
    assert len(first) == 2
    rig.storage.fail_on = None
    await rig.pipeline.run(render_id)

    assert rig.render(render_id).status == "completed"
    assert [key for key in rig.storage.puts if "/signed/16x9" in key] == first
    assert len([key for key in rig.storage.puts if "/signed/" in key]) == 11
    assert all(item.c2pa_status == "verified" for item in rig.world.renditions.values())


async def test_a_certificate_that_cannot_sign_fails_the_render(rig: Rig) -> None:
    def self_signed(settings: Settings) -> ContentSigner | None:
        return ContentSigner(self_signed_key(), TrustPolicy(), settings.observability.release_version)

    render_id = await rig.queue_render()

    await pipeline_with(rig, self_signed).run(render_id)

    render = rig.render(render_id)
    assert (render.status, render.error_code) == ("failed", "provenance_failed")
    assert not rig.world.renditions


async def test_an_output_that_fails_verification_fails_the_render(rig: Rig) -> None:
    def foreign_anchor(settings: Settings) -> ContentSigner | None:
        signer = content_signer_for(settings)
        assert signer is not None
        strict = TrustPolicy(development_chain().root_pem, require_trusted=True)
        return ContentSigner(signer.key, strict, signer.release_version)

    render_id = await rig.queue_render()

    await pipeline_with(rig, foreign_anchor).run(render_id)

    render = rig.render(render_id)
    assert (render.status, render.error_code) == ("failed", "provenance_failed")
    assert render.error_message == "The content credentials could not be signed or verified."


async def test_without_provenance_renditions_stay_unsigned(tmp_path: Path) -> None:
    rig = build_rig(tmp_path / "work")
    render_id = await rig.queue_render()

    await rig.pipeline.run(render_id)

    assert all(item.c2pa_status != "verified" for item in rig.world.renditions.values())
    assert "signed" not in rig.render(render_id).checkpoints[RenderStage.FINALIZING.value]


async def test_a_cloned_voice_makes_the_manifest_realistic(rig: Rig, tmp_path: Path) -> None:
    cloned = VOICE.model_copy(update={"cloned": True})
    render_id = await rig.queue_render(stored_options(request_options(), cloned, 24))

    await rig.pipeline.run(render_id)

    path = stored(rig, f"media/u/{USER_A}/renders/{render_id}/16x9.mp4", tmp_path)
    expected = Expectation(COMPOSITE, 0, AiDisclosure.REALISTIC_SYNTHETIC)
    assert verify_file_sync(path, "video/mp4", signer_of(rig).trust, expected).ok


def scene_ref(asset_id: UUID) -> SceneAssetRef:
    return SceneAssetRef(asset_id=asset_id, kind="image", role="photo", alt_text="A photo", variants={"16:9": asset_id})


def test_the_option_helpers_read_the_voice_and_the_scene_assets() -> None:
    first, second = uuid4(), uuid4()
    plain = render_options()
    with_assets = plain.model_copy(update={"assets": [scene_ref(first), scene_ref(second), scene_ref(first)]})
    cloned = stored_options(request_options(), VOICE.model_copy(update={"cloned": True}), 24)

    assert scene_asset_ids(with_assets) == [first, second]
    assert scene_asset_ids(plain) == []
    assert not uses_cloned_voice(plain)
    assert uses_cloned_voice(cloned)


@dataclass
class RecordingIngredients:
    asked: list[tuple[UUID, list[UUID]]]

    async def __call__(
        self, session: AsyncSession, owner_id: UUID, asset_ids: Sequence[UUID]
    ) -> list[IngredientSource]:
        del session
        self.asked.append((owner_id, list(asset_ids)))
        return []


async def test_scene_assets_are_loaded_as_ingredients_for_the_owner(rig: Rig) -> None:
    loader = RecordingIngredients([])
    stage = FinalizingStage(rig.deps, scene_ingredients=loader)
    asset_id = uuid4()
    options = render_options().model_copy(update={"assets": [scene_ref(asset_id)]})

    sources = await stage.ingredient_sources_for(USER_A, options)

    assert sources == []
    assert loader.asked == [(USER_A, [asset_id])]


def test_the_certificate_expiry_is_reported_by_the_periodic_task(monkeypatch: pytest.MonkeyPatch) -> None:
    reported: list[float] = []
    target = "motionile.modules.media.provenance_signing.emit_signing_certificate_days_left"
    monkeypatch.setattr(target, reported.append)

    assert report_certificate_expiry(make_settings(), SystemClock())
    assert len(reported) == 1
    assert reported[0] > 0
    disabled = make_settings().model_copy(update={"provenance": ProvenanceSettings(enabled=False)})
    assert not report_certificate_expiry(disabled, SystemClock())
    assert not report_certificate_expiry(deployed_settings(AppEnv.STAGING), SystemClock())
