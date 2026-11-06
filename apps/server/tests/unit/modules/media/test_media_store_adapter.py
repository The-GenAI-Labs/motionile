from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

import pytest
from tests.unit.engine.media.support import webp_frame
from tests.unit.modules.media.scene_media_support import (
    JOB_ID,
    USER_ID,
    LinkedAssets,
    fake_transaction,
)

from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.llm.models import CallContext, LlmUsage
from motionile.engine.media import AssetProvenance, LikenessVerdict, MediaSource
from motionile.engine.media.frames import FrameSequence
from motionile.engine.media.ports import LikenessRequest, MediaItem, OriginalMedia
from motionile.engine.media.screening import clean_screen
from motionile.engine.media.variants import Still, build_variants
from motionile.engine.safety import Decision, SafetyVerdict, SubjectType, TextSubject
from motionile.modules.credits import UsageEntry
from motionile.modules.media import media_store_adapter
from motionile.modules.media.assets import AssetService
from motionile.modules.media.domain import AssetKind
from motionile.modules.media.media_store_adapter import (
    JobImageAllowance,
    RecordedMediaUsage,
    SafetyLikenessCheck,
    SceneMediaStore,
    ai_system_label,
    labelled_still,
    upload_variants,
)
from motionile.modules.safety import SafetyService

GENERATED_AT = datetime(2026, 11, 6, tzinfo=UTC)
GENERATED = AssetProvenance(
    source=MediaSource.GENERATED,
    provider="openai",
    model="gpt-image-2.5-flare-2026-09-08",
    prompt_sha256="a" * 64,
    screening=clean_screen(),
)
STOCK = AssetProvenance(
    source=MediaSource.STOCK,
    provider="pexels",
    stock_id="123",
    page_url="https://www.pexels.com/photo/123/",
    license_name="Pexels License (Terms 2026-10-20)",
    license_url="https://www.pexels.com/license/",
    attribution_text="Photo by A on Pexels",
)


def image_item(provenance: AssetProvenance, *, aspects: tuple[AspectName, ...] = ("16:9", "1:1")) -> MediaItem:
    source = webp_frame("source")
    return MediaItem(
        user_id=USER_ID,
        job_id=JOB_ID,
        scene_id="intro",
        request_id="m1",
        role="illustration",
        alt_text="A misty forest",
        provenance=provenance,
        original=OriginalMedia(data=source, media_type="image/webp"),
        stills=build_variants(source, list(aspects)),
    )


def store() -> tuple[SceneMediaStore, LinkedAssets]:
    assets = LinkedAssets()
    return SceneMediaStore(fake_transaction, cast("AssetService", assets), assets.repository), assets


async def test_generated_stills_are_stored_with_provenance_and_the_digital_source_type() -> None:
    media_store, assets = store()

    reference = await media_store.save(image_item(GENERATED))

    original, *variants = assets.stored
    assert original.spec.kind is AssetKind.MEDIA_ORIGINAL
    assert original.spec.key.startswith(f"private/u/{USER_ID}/scene-media/")
    assert original.data == webp_frame("source")
    assert [stored.spec.kind for stored in variants] == [AssetKind.SCENE_IMAGE, AssetKind.SCENE_IMAGE]
    assert all(stored.spec.key.startswith(f"media/u/{USER_ID}/scene-media/") for stored in variants)
    assert all(b"trainedAlgorithmicMedia" in stored.data for stored in variants)
    assert b"trainedAlgorithmicMedia" not in original.data
    assert reference.kind == "image"
    assert reference.asset_id == variants[0].view.id
    assert reference.variants == {"16:9": variants[0].view.id, "1:1": variants[1].view.id}
    writes = {asset_id: (source, provenance) for asset_id, source, provenance in assets.repository.provenance_writes}
    assert writes[original.view.id] == ("generated", None)
    stored_provenance = writes[reference.asset_id][1]
    assert stored_provenance is not None
    assert stored_provenance["originalAssetId"] == str(original.view.id)


async def test_stock_stills_keep_their_bytes_and_credit() -> None:
    media_store, assets = store()

    reference = await media_store.save(image_item(STOCK, aspects=("9:16",)))

    variant = assets.stored[1]
    assert b"trainedAlgorithmicMedia" not in variant.data
    provenance = assets.repository.assets_by_id[reference.asset_id].provenance
    assert provenance is not None
    assert provenance["attributionText"] == "Photo by A on Pexels"


async def test_a_clip_is_stored_as_one_sequence_with_a_poster_and_the_mp4_original() -> None:
    media_store, assets = store()
    frames = tuple(webp_frame(str(index)) for index in range(6))
    sequence = FrameSequence(frames=frames, fps=30, width=640, height=360)
    item = MediaItem(
        user_id=USER_ID,
        job_id=JOB_ID,
        scene_id="intro",
        request_id="m1",
        role="b-roll",
        alt_text="Waves",
        provenance=STOCK,
        original=OriginalMedia(data=b"mp4-bytes", media_type="video/mp4"),
        stills={"16:9": Still(data=frames[0], width=640, height=360)},
        sequences={"16:9": sequence},
    )

    reference = await media_store.save(item)

    original, poster, frames_asset = assets.stored
    assert (original.spec.kind, original.spec.content_type) == (AssetKind.MEDIA_ORIGINAL, "video/mp4")
    assert original.spec.key.endswith("/original.mp4")
    assert poster.spec.kind is AssetKind.SCENE_IMAGE
    assert frames_asset.spec.kind is AssetKind.SCENE_SEQUENCE
    assert frames_asset.spec.key.endswith("/frames.webps")
    assert frames_asset.data == sequence.concatenated()
    assert frames_asset.spec.metadata["posterAssetId"] == str(poster.view.id)
    assert (reference.kind, reference.asset_id) == ("sequence", frames_asset.view.id)
    assert (reference.fps, reference.frame_count, reference.duration_ms) == (30, 6, 200)


async def test_uploads_are_found_again_only_by_their_owner() -> None:
    media_store, assets = store()
    provenance = AssetProvenance(source=MediaSource.USER_UPLOAD, rights_attested_at=GENERATED_AT)
    item = image_item(provenance, aspects=("16:9", "9:16", "1:1"))

    reference = await media_store.save(item)
    found = await media_store.existing(USER_ID, reference.asset_id)

    assert found is not None
    assert found.asset.variants == reference.variants
    assert found.provenance.source is MediaSource.USER_UPLOAD
    assert await media_store.existing(uuid4(), reference.asset_id) is None
    generated = await media_store.save(image_item(GENERATED))
    assert await media_store.existing(USER_ID, generated.asset_id) is None
    assert len(assets.stored) == 7


def test_upload_variants_ignore_malformed_entries() -> None:
    asset_id = uuid4()
    raw: dict[str, Any] = {"variants": {"16:9": str(asset_id), "4:3": str(asset_id), "1:1": "nope", "9:16": 7}}

    assert upload_variants(raw) == {"16:9": asset_id}
    assert upload_variants({}) == {}


def test_ai_system_labels_follow_the_iptc_pattern() -> None:
    assert ai_system_label(GENERATED) == "openai gpt-image-2.5-flare-2026-09-08"
    odd = GENERATED.model_copy(update={"provider": "fake", "model": "fake/model:1"})
    assert ai_system_label(odd) == "fake fake-model-1"
    assert labelled_still(Still(data=webp_frame("x"), width=640, height=360), STOCK) == webp_frame("x")


async def test_the_allowance_counts_down() -> None:
    allowance = JobImageAllowance(remaining=2)

    assert [await allowance.take(USER_ID, JOB_ID) for _ in range(3)] == [True, True, False]
    assert allowance.taken == 2


async def test_usage_rows_are_keyed_by_kind_and_blocked_attempts_are_kept_apart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entries: list[UsageEntry] = []
    spends: list[tuple[str, str, int]] = []

    async def recorder(session: object, entry: UsageEntry) -> object:
        del session
        entries.append(entry)
        return uuid4()

    monkeypatch.setattr(media_store_adapter, "record_usage", recorder)

    def spend(kind: str, *, provider: str, cost_micros: int) -> None:
        spends.append((kind, provider, cost_micros))

    monkeypatch.setattr(media_store_adapter, "emit_media_spend", spend)
    usage = LlmUsage(
        provider="openai", model="m", input_tokens=1, output_tokens=2, cached_input_tokens=0, cost_micros_usd=41
    )
    images = RecordedMediaUsage(fake_transaction, "generated_image")
    searches = RecordedMediaUsage(fake_transaction, "stock_search")

    await images.record(CallContext(USER_ID, JOB_ID, "media", "job:s1:m1:generate:0:image:1"), usage)
    await images.record(CallContext(USER_ID, JOB_ID, "media", "job:s1:m1:generate:0:image:1:blocked"), usage)
    await searches.record(CallContext(USER_ID, None, "media", "stock-search:1"), usage)

    assert [entry.key.split(":")[0] for entry in entries] == ["media-image", "media-image-blocked", "media-search"]
    assert all(len(entry.key.split(":")[1]) == 64 for entry in entries)
    assert (entries[0].stage, entries[0].job_id, entries[0].cost_micros_usd) == ("media", JOB_ID, 41)
    assert spends == [("generated_image", "openai", 41), ("stock_search", "openai", 41)]


@dataclass
class RecordingSafety:
    recorded: list[tuple[TextSubject, LikenessVerdict, str | None]] = field(
        default_factory=list[tuple[TextSubject, LikenessVerdict, str | None]]
    )

    async def record_likeness(
        self, subject: TextSubject, verdict: LikenessVerdict, *, provider: str | None = None, latency_ms: int = 0
    ) -> SafetyVerdict:
        del latency_ms
        self.recorded.append((subject, verdict, provider))
        return SafetyVerdict(Decision.ALLOW if verdict.allowed else Decision.BLOCK, None, None)


@dataclass
class CountingModel:
    calls: int = 0

    async def judge(self, request: LikenessRequest, context: CallContext) -> LikenessVerdict:
        del request, context
        self.calls += 1
        return LikenessVerdict(allowed=True)


async def test_likeness_decisions_are_recorded_with_their_source() -> None:
    safety, model = RecordingSafety(), CountingModel()
    check = SafetyLikenessCheck(model, cast("SafetyService", safety))
    context = CallContext(USER_ID, JOB_ID, "media", "job:likeness")

    refused = await check.check(LikenessRequest("the Nike logo", "media_request", "photo", False), context)
    allowed = await check.check(LikenessRequest("a quiet lake", "stock_query", "photo", False), context)

    assert not refused.allowed
    assert allowed.allowed
    assert model.calls == 1
    (first, _, first_provider), (second, _, second_provider) = safety.recorded
    assert (first.subject_type, first_provider) == (SubjectType.GENERATION_PROMPT, "likeness_rules")
    assert (second.subject_type, second_provider) == (SubjectType.STOCK_QUERY, "likeness_model")
    assert (first.user_id, first.job_id, first.untrusted) == (USER_ID, JOB_ID, False)
