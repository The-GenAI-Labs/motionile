from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from tests.unit.engine.media.support import (
    JOB_ID,
    UNAVAILABLE,
    USER_ID,
    CountingAllowance,
    FakeClipExtractor,
    MemoryStore,
    RecordingLedger,
    ScriptedLikeness,
    ScriptedSafety,
    media_request,
    verdict,
    webp_frame,
)

from motionile.engine.ai.llm.images import ImageClientConfig, TracedImageGenerator
from motionile.engine.ai.storyboard_v3 import MediaSelection
from motionile.engine.media.images.base import ImageRouter
from motionile.engine.media.images.fake import BLOCKED_MARKER, FakeImageBackend
from motionile.engine.media.likeness import LikenessUnavailableError
from motionile.engine.media.policy import MediaOption, MediaSwitches
from motionile.engine.media.ports import StoredMedia
from motionile.engine.media.resolve import (
    FallbackCode,
    MediaDependencies,
    MediaFallback,
    MediaJob,
    MediaResolver,
    ResolvedMedia,
    ResolverConfig,
)
from motionile.engine.media.screening import FakeImageScreener, clean_screen
from motionile.engine.media.stock.catalog import StockCatalog
from motionile.engine.media.stock.fake import FakeStockProvider
from motionile.engine.media.types import AssetProvenance, LikenessVerdict, MediaSource, SceneAssetRef, ScreenResult
from motionile.engine.media.variants import inspect_image
from motionile.engine.safety.types import Decision, SubjectType


async def no_sleep(delay: float) -> None:
    del delay


JOB = MediaJob(user_id=USER_ID, job_id=JOB_ID, scene_id="s1", scene_duration_ms=5_000, call_key="job")


@dataclass
class TextFlaggingScreener:
    findings: list[ScreenResult]
    calls: int = 0

    async def screen(self, image: bytes, subject: object, context: object) -> ScreenResult:
        del image, subject, context
        self.calls += 1
        return self.findings.pop(0) if self.findings else clean_screen()


@dataclass
class Harness:
    safety: ScriptedSafety = field(default_factory=ScriptedSafety)
    likeness: ScriptedLikeness = field(default_factory=ScriptedLikeness)
    screener: FakeImageScreener | TextFlaggingScreener = field(default_factory=FakeImageScreener)
    store: MemoryStore = field(default_factory=MemoryStore)
    allowance: CountingAllowance = field(default_factory=CountingAllowance)
    backend: FakeImageBackend = field(default_factory=FakeImageBackend)
    stock: list[FakeStockProvider] = field(default_factory=lambda: [FakeStockProvider()])
    clips: FakeClipExtractor | None = field(default_factory=FakeClipExtractor)
    ledger: RecordingLedger = field(default_factory=RecordingLedger)
    switches: MediaSwitches = field(default_factory=MediaSwitches)

    def resolver(self) -> MediaResolver:
        generator = TracedImageGenerator(
            self.backend,
            ledger=self.ledger,
            inspect=inspect_image,
            config=ImageClientConfig(cost_fallback_micros_usd=60_000),
            sleep=no_sleep,
        )
        dependencies = MediaDependencies(
            safety=self.safety,
            likeness=self.likeness,
            screener=self.screener,
            store=self.store,
            allowance=self.allowance,
            images=ImageRouter([generator]),
            stock=StockCatalog(self.stock),
            clips=self.clips,
        )
        return MediaResolver(dependencies, ResolverConfig(switches=self.switches))


async def test_an_illustration_is_generated_screened_and_stored_with_provenance() -> None:
    harness = Harness()

    outcome = await harness.resolver().resolve(media_request(aspects=("16:9", "9:16")), JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.source is MediaSource.GENERATED
    assert (outcome.generated_images, outcome.cost_micros_usd) == (1, 0)
    assert outcome.asset.kind == "image"
    provenance = outcome.provenance
    assert (provenance.provider, provenance.model, provenance.photographic) == ("fake", "fake-image-1", False)
    assert provenance.prompt_sha256 is not None
    assert provenance.screening == clean_screen()
    item = harness.store.items[0]
    assert set(item.stills) == {"16:9", "9:16"}
    assert item.original is not None
    assert item.original.media_type == "image/webp"
    assert inspect_image(item.original.data).width == 512
    assert [subject.subject_type for subject in harness.safety.texts] == [SubjectType.GENERATION_PROMPT]
    image_subject = harness.safety.images[0]
    assert (image_subject.subject_type, image_subject.own_generator) == (SubjectType.IMAGE_GENERATED, True)
    assert harness.ledger.records[0][0].call_key == "job:s1:m1:generate:0:image:1"
    assert harness.ledger.records[0][0].stage == "media"


async def test_text_in_a_generated_image_triggers_one_stricter_regeneration() -> None:
    text = clean_screen().model_copy(update={"contains_text": True})
    harness = Harness(screener=TextFlaggingScreener([text]))

    outcome = await harness.resolver().resolve(media_request(), JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.generated_images == 2
    assert harness.allowance.taken == 2
    assert "Absolutely no writing" not in harness.backend.prompts[0]
    assert "Absolutely no writing" in harness.backend.prompts[1]


async def test_persistent_text_falls_back_to_stock() -> None:
    text = clean_screen().model_copy(update={"contains_text": True})
    harness = Harness(screener=TextFlaggingScreener([text, text]))

    outcome = await harness.resolver().resolve(media_request(), JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.source is MediaSource.STOCK
    assert outcome.generated_images == 2


async def test_a_face_in_a_generated_image_is_not_regenerated() -> None:
    face = clean_screen().model_copy(update={"contains_face": True})
    harness = Harness(screener=TextFlaggingScreener([face]), stock=[])

    outcome = await harness.resolver().resolve(media_request(role="icon"), JOB)

    assert outcome == MediaFallback("m1", FallbackCode.IMAGE_REJECTED, 1, 0)


async def test_the_generation_allowance_is_respected() -> None:
    harness = Harness(allowance=CountingAllowance(remaining=0), stock=[])

    outcome = await harness.resolver().resolve(media_request(role="icon"), JOB)

    assert isinstance(outcome, MediaFallback)
    assert outcome.code is FallbackCode.GENERATION_LIMIT
    assert harness.backend.prompts == []


async def test_a_provider_block_falls_back_to_stock_without_failover() -> None:
    harness = Harness()
    request = media_request(description=f"a quiet harbour {BLOCKED_MARKER}")

    outcome = await harness.resolver().resolve(request, JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.source is MediaSource.STOCK
    assert outcome.generated_images == 0


async def test_a_photo_comes_from_stock_with_its_licence_and_credit() -> None:
    harness = Harness()

    outcome = await harness.resolver().resolve(media_request(role="photo"), JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.source is MediaSource.STOCK
    provenance = outcome.provenance
    assert provenance.license_name == "Pixabay Content License (Terms 2026-10-20)"
    assert outcome.attribution is not None
    assert outcome.attribution.endswith("from Pixabay")
    assert provenance.attribution_text == outcome.attribution
    assert harness.backend.prompts == []
    assert harness.safety.texts[0].subject_type is SubjectType.GENERATION_PROMPT
    image_subject = harness.safety.images[0]
    assert (image_subject.subject_type, image_subject.own_generator) == (SubjectType.IMAGE_STOCK, False)


async def test_promotional_formats_skip_stock_with_people() -> None:
    people = clean_screen().model_copy(update={"contains_person": True})
    harness = Harness(screener=TextFlaggingScreener([people, people, people]))

    outcome = await harness.resolver().resolve(media_request(role="photo"), JOB)
    assert isinstance(outcome, ResolvedMedia)

    promotional = replace(JOB, promotional=True)
    harness = Harness(screener=TextFlaggingScreener([people, people, people]))
    outcome = await harness.resolver().resolve(media_request(role="photo"), promotional)

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.source is MediaSource.GENERATED
    assert outcome.provenance.photographic


async def test_stock_only_never_generates() -> None:
    harness = Harness(stock=[FakeStockProvider(hits_per_query=0)])
    job = replace(JOB, option="stock_only")

    outcome = await harness.resolver().resolve(media_request(), job)

    assert outcome == MediaFallback("m1", FallbackCode.STOCK_NO_MATCH, 0, 0)
    assert harness.backend.prompts == []


@pytest.mark.parametrize(
    ("job_option", "selection", "switches", "code"),
    [
        ("none", MediaSelection(), MediaSwitches(), FallbackCode.NOT_REQUESTED),
        ("auto", MediaSelection(kind="none"), MediaSwitches(), FallbackCode.NOT_REQUESTED),
        ("auto", MediaSelection(), MediaSwitches(enabled=False), FallbackCode.MEDIA_DISABLED),
    ],
)
async def test_media_that_is_not_wanted_is_never_checked(
    job_option: MediaOption, selection: MediaSelection, switches: MediaSwitches, code: FallbackCode
) -> None:
    harness = Harness(switches=switches)
    job = replace(JOB, option=job_option)

    outcome = await harness.resolver().resolve(media_request(selection=selection), job)

    assert outcome == MediaFallback("m1", code, 0, 0)
    assert harness.safety.texts == []


async def test_a_refused_description_stops_every_source() -> None:
    harness = Harness(likeness=ScriptedLikeness(LikenessVerdict(allowed=False, reasons=["public_figure"])))

    outcome = await harness.resolver().resolve(media_request(role="photo"), JOB)

    assert outcome == MediaFallback("m1", FallbackCode.LIKENESS_REFUSED, 0, 0)
    assert harness.stock[0].queries == []


@pytest.mark.parametrize(
    ("safety", "likeness", "code"),
    [
        (ScriptedSafety(text_verdict=verdict(Decision.BLOCK, "moderation_hate")), ScriptedLikeness(), "prompt_refused"),
        (
            ScriptedSafety(text_verdict=verdict(Decision.REVIEW, "moderation_hate")),
            ScriptedLikeness(),
            "prompt_refused",
        ),
        (ScriptedSafety(text_verdict=UNAVAILABLE), ScriptedLikeness(), "safety_unavailable"),
        (ScriptedSafety(), ScriptedLikeness(error=LikenessUnavailableError("down")), "safety_unavailable"),
    ],
)
async def test_unsafe_or_unchecked_descriptions_fail_closed(
    safety: ScriptedSafety, likeness: ScriptedLikeness, code: str
) -> None:
    harness = Harness(safety=safety, likeness=likeness)

    outcome = await harness.resolver().resolve(media_request(), JOB)

    assert isinstance(outcome, MediaFallback)
    assert outcome.code.value == code
    assert harness.backend.prompts == []


async def test_an_unavailable_image_check_fails_closed() -> None:
    harness = Harness(safety=ScriptedSafety(image_verdict=UNAVAILABLE))

    outcome = await harness.resolver().resolve(media_request(), JOB)

    assert isinstance(outcome, MediaFallback)
    assert outcome.code is FallbackCode.SAFETY_UNAVAILABLE
    assert harness.store.items == []


async def test_an_unavailable_screener_fails_closed() -> None:
    harness = Harness(screener=FakeImageScreener(unavailable=True))

    outcome = await harness.resolver().resolve(media_request(), JOB)

    assert isinstance(outcome, MediaFallback)
    assert outcome.code is FallbackCode.SAFETY_UNAVAILABLE


async def test_failing_providers_fall_back_without_raising() -> None:
    harness = Harness(stock=[FakeStockProvider(unavailable=True)])
    request = media_request(description="a quiet harbour [fake-image-unavailable]")

    outcome = await harness.resolver().resolve(request, JOB)

    assert outcome == MediaFallback("m1", FallbackCode.STOCK_UNAVAILABLE, 0, 0)


async def test_b_roll_becomes_one_moderated_frame_sequence_at_the_primary_crop() -> None:
    harness = Harness(stock=[FakeStockProvider(video_clip=b"mp4-bytes")])
    job = replace(JOB, scene_duration_ms=20_000)

    outcome = await harness.resolver().resolve(media_request(role="b-roll", aspects=("16:9", "9:16")), job)

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.asset.kind == "sequence"
    assert outcome.attribution is not None
    assert outcome.attribution.startswith("Video by")
    extractions = harness.clips.extractions if harness.clips is not None else []
    assert [(item.width, item.height, item.max_ms, item.fps) for item in extractions] == [(720, 720, 8_000, 30)]
    item = harness.store.items[0]
    assert set(item.sequences) == {"1:1"}
    assert item.stills["1:1"].data == item.sequences["1:1"].frames[0]
    frame_checks = [subject for subject in harness.safety.images if subject.subject_type is SubjectType.CLIP_FRAME]
    assert len(frame_checks) == 2
    assert isinstance(harness.screener, FakeImageScreener)
    assert len(harness.screener.screened) == 2


async def test_a_single_aspect_clip_uses_that_aspect() -> None:
    harness = Harness(stock=[FakeStockProvider(video_clip=b"mp4-bytes")])

    await harness.resolver().resolve(media_request(role="b-roll", aspects=("9:16",)), JOB)

    extractions = harness.clips.extractions if harness.clips is not None else []
    assert [(item.width, item.height, item.max_ms) for item in extractions] == [(720, 1280, 5_000)]


async def test_a_flagged_clip_frame_rejects_the_clip() -> None:
    harness = Harness(stock=[FakeStockProvider(video_clip=b"mp4-bytes", hits_per_query=1)])
    harness.safety.blocked_images = frozenset({webp_frame(f"{len(b'mp4-bytes')}:11")})

    outcome = await harness.resolver().resolve(media_request(role="b-roll"), JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.asset.kind == "image"
    assert outcome.source is MediaSource.STOCK


async def test_clips_are_unavailable_without_an_extractor() -> None:
    harness = Harness(stock=[FakeStockProvider(video_clip=b"mp4")], clips=None)

    outcome = await harness.resolver().resolve(
        media_request(role="b-roll", selection=MediaSelection(kind="stock", provider="pixabay", stock_id="7")), JOB
    )

    assert outcome == MediaFallback("m1", FallbackCode.CLIP_UNAVAILABLE, 0, 0)


async def test_a_picked_stock_item_is_looked_up_screened_and_used() -> None:
    harness = Harness()
    selection = MediaSelection(kind="stock", provider="pixabay", stock_id="123456")

    outcome = await harness.resolver().resolve(media_request(role="photo", selection=selection), JOB)

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.provenance.stock_id == "123456"
    assert harness.stock[0].downloads == ["123456"]
    assert harness.safety.texts[0].subject_type is SubjectType.STOCK_QUERY


async def test_an_unknown_picked_provider_falls_back() -> None:
    harness = Harness()
    selection = MediaSelection(kind="stock", provider="pexels", stock_id="1")

    outcome = await harness.resolver().resolve(media_request(selection=selection), JOB)

    assert outcome == MediaFallback("m1", FallbackCode.STOCK_UNAVAILABLE, 0, 0)


async def test_an_owned_upload_is_used_without_new_checks() -> None:
    harness = Harness()
    asset_id = uuid4()
    provenance = AssetProvenance(source=MediaSource.USER_UPLOAD, rights_attested_at=datetime(2026, 11, 6, tzinfo=UTC))
    asset = SceneAssetRef(asset_id=asset_id, kind="image", role="photo", alt_text="mine", variants={"16:9": asset_id})
    harness.store.uploads[asset_id] = StoredMedia(asset=asset, provenance=provenance)

    outcome = await harness.resolver().resolve(
        media_request(selection=MediaSelection(kind="upload", asset_id=asset_id)), JOB
    )
    missing = await harness.resolver().resolve(
        media_request(selection=MediaSelection(kind="upload", asset_id=uuid4())), JOB
    )

    assert isinstance(outcome, ResolvedMedia)
    assert outcome.source is MediaSource.USER_UPLOAD
    assert (outcome.asset.asset_id, outcome.asset.variants) == (asset_id, {"16:9": asset_id})
    assert (outcome.asset.role, outcome.asset.alt_text) == ("illustration", "A misty pine forest at dawn")
    assert harness.safety.texts == []
    assert missing == MediaFallback("m1", FallbackCode.UPLOAD_NOT_FOUND, 0, 0)
