import io
from dataclasses import dataclass, field
from datetime import timedelta
from typing import cast
from uuid import UUID, uuid4

import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession
from tests.unit.engine.media.support import media_request, verdict, webp_frame
from tests.unit.modules.media.scene_media_support import (
    JOB_ID,
    NOW,
    OTHER_ID,
    SCENE_ID,
    USER_ID,
    FakeDelivery,
    FakeSceneMediaRepository,
    asset_row,
    fake_transaction,
)

from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.storyboard_v3 import MediaRequest, MediaSelection
from motionile.engine.media import AssetProvenance, LikenessVerdict, MediaSource, SceneAssetRef
from motionile.engine.media.policy import MediaSwitches
from motionile.engine.media.ports import MediaItem
from motionile.engine.media.resolve import FallbackCode, MediaFallback, MediaJob, MediaResolver, ResolvedMedia
from motionile.engine.media.stock.catalog import StockCatalog
from motionile.engine.media.stock.fake import FakeStockProvider
from motionile.engine.safety import Decision, ImageSubject, SafetyVerdict, TextSubject
from motionile.modules.media.assets import AssetView
from motionile.modules.media.delivery import MediaDelivery
from motionile.modules.media.domain import AssetKind, AssetStatus
from motionile.modules.media.media_store_adapter import SceneMediaStore
from motionile.modules.media.scene_media_exceptions import (
    JobMediaNotFoundError,
    MediaUnavailableError,
    RightsAttestationRequiredError,
    SceneUploadInvalidError,
    SceneUploadTooLargeError,
    StockItemNotFoundError,
    StockSearchUnavailableError,
)
from motionile.modules.media.scene_media_repository import UsageAggregate
from motionile.modules.media.scene_media_schemas import StockResolveRequest, StockSearchQuery
from motionile.modules.media.scene_media_service import (
    MediaUsageService,
    SceneMediaOutcome,
    SceneMediaService,
    SceneScope,
    SceneUploadService,
    StockSearchService,
    SwitchSource,
    media_credit_of,
    sniff_image_type,
)
from motionile.modules.safety import ContentBlockedError, ImageUploadsUnavailableError, SafetyService

UPLOAD_LIMIT = 10 * 1024 * 1024
SCOPE = SceneScope(user_id=USER_ID, job_id=JOB_ID, scene_id=SCENE_ID, scene_key="intro")
JOB = MediaJob(user_id=USER_ID, job_id=JOB_ID, scene_id="intro", scene_duration_ms=5_000, call_key="job")
STOCK = AssetProvenance(
    source=MediaSource.STOCK,
    provider="pexels",
    stock_id="42",
    page_url="https://www.pexels.com/photo/42/",
    license_name="Pexels License (Terms 2026-10-20)",
    license_url="https://www.pexels.com/license/",
    attribution_text="Photo by A on Pexels",
)
GENERATED = AssetProvenance(
    source=MediaSource.GENERATED, provider="openai", model="m", prompt_sha256="b" * 64, photographic=True
)


def asset_view(kind: AssetKind, key: str, **metadata: object) -> AssetView:
    return AssetView(
        id=uuid4(),
        owner_user_id=USER_ID,
        kind=kind,
        storage_key=key,
        content_type="image/webp",
        size_bytes=1,
        sha256=b"\x00" * 32,
        duration_ms=200 if kind is AssetKind.SCENE_SEQUENCE else None,
        width=640,
        height=360,
        status=AssetStatus.READY,
        metadata=metadata,
        created_at=NOW,
    )


def seeded_image(repository: FakeSceneMediaRepository, provenance: AssetProvenance) -> SceneAssetRef:
    view = asset_view(AssetKind.SCENE_IMAGE, f"media/u/{USER_ID}/scene-media/{uuid4()}/16x9.webp")
    repository.add_asset(
        asset_row(view, provenance.model_dump(mode="json", by_alias=True, exclude_none=True), provenance.source.value)
    )
    return SceneAssetRef(asset_id=view.id, kind="image", role="photo", alt_text="x", variants={"16:9": view.id})


def seeded_sequence(repository: FakeSceneMediaRepository, provenance: AssetProvenance) -> SceneAssetRef:
    poster = asset_view(AssetKind.SCENE_IMAGE, f"media/u/{USER_ID}/scene-media/{uuid4()}/16x9.webp")
    frames = asset_view(
        AssetKind.SCENE_SEQUENCE,
        f"private/u/{USER_ID}/scene-media/{uuid4()}/frames.webps",
        fps=30,
        frameCount=6,
        posterAssetId=str(poster.id),
    )
    dumped = provenance.model_dump(mode="json", by_alias=True, exclude_none=True)
    repository.add_asset(asset_row(poster, dumped, provenance.source.value))
    repository.add_asset(asset_row(frames, dumped, provenance.source.value))
    return SceneAssetRef(
        asset_id=frames.id, kind="sequence", role="b-roll", alt_text="x", fps=30, frame_count=6, duration_ms=200
    )


@dataclass
class ScriptedResolver:
    outcomes: list[ResolvedMedia | MediaFallback]
    calls: list[MediaRequest] = field(default_factory=list[MediaRequest])

    async def resolve(self, request: MediaRequest, job: MediaJob) -> ResolvedMedia | MediaFallback:
        del job
        self.calls.append(request)
        return self.outcomes.pop(0)


def resolved(reference: SceneAssetRef, provenance: AssetProvenance) -> ResolvedMedia:
    return ResolvedMedia("m1", provenance.source, reference, provenance, provenance.attribution_text, 0, 0)


def service(repository: FakeSceneMediaRepository) -> SceneMediaService:
    return SceneMediaService(fake_transaction, cast("MediaDelivery", FakeDelivery()), repository)


def owned() -> FakeSceneMediaRepository:
    repository = FakeSceneMediaRepository()
    repository.owned_scenes.add((USER_ID, SCENE_ID))
    repository.owned_jobs.add((USER_ID, JOB_ID))
    return repository


async def test_a_new_request_is_resolved_once_and_then_reused() -> None:
    repository = owned()
    reference = seeded_image(repository, STOCK)
    resolver = ScriptedResolver([resolved(reference, STOCK)])
    scene_media = service(repository)
    request = media_request(role="photo")

    first = await scene_media.resolve_scene(SCOPE, [request], JOB, cast("MediaResolver", resolver))
    second = await scene_media.resolve_scene(SCOPE, [request], JOB, cast("MediaResolver", resolver))

    assert len(resolver.calls) == 1
    assert first[0].status == second[0].status == "ready"
    assert second[0].asset is not None
    assert second[0].asset.asset_id == reference.asset_id
    assert second[0].asset.alt_text == request.alt_text
    assert second[0].attribution == "Photo by A on Pexels"
    record = repository.records[(SCENE_ID, "m1")]
    assert (record.status, record.source, record.asset_id, record.attempts) == ("ready", "stock", reference.asset_id, 1)


async def test_a_changed_stock_selection_is_resolved_again() -> None:
    repository = owned()
    first_reference = seeded_image(repository, STOCK)
    other = STOCK.model_copy(update={"stock_id": "99"})
    second_reference = seeded_image(repository, other)
    resolver = ScriptedResolver([resolved(first_reference, STOCK), resolved(second_reference, other)])
    scene_media = service(repository)

    await scene_media.resolve_scene(SCOPE, [media_request(role="photo")], JOB, cast("MediaResolver", resolver))
    picked = media_request(role="photo", selection=MediaSelection(kind="stock", provider="pexels", stock_id="99"))
    outcome = await scene_media.resolve_scene(SCOPE, [picked], JOB, cast("MediaResolver", resolver))
    again = await scene_media.resolve_scene(SCOPE, [picked], JOB, cast("MediaResolver", resolver))

    assert len(resolver.calls) == 2
    assert outcome[0].asset is not None
    assert outcome[0].asset.asset_id == second_reference.asset_id
    assert again[0].asset is not None
    assert again[0].asset.asset_id == second_reference.asset_id


async def test_fallbacks_are_recorded_and_retried_until_the_attempt_limit() -> None:
    repository = owned()
    fallback = MediaFallback("m1", FallbackCode.STOCK_UNAVAILABLE, 0, 0)
    resolver = ScriptedResolver([fallback] * 5)
    scene_media = service(repository)
    outcomes: list[SceneMediaOutcome] = []

    for _ in range(6):
        outcomes = await scene_media.resolve_scene(SCOPE, [media_request()], JOB, cast("MediaResolver", resolver))

    assert len(resolver.calls) == 5
    assert outcomes[0].status == "fallback"
    assert outcomes[0].failure_code == "stock_unavailable"
    assert repository.records[(SCENE_ID, "m1")].attempts == 5


async def test_a_none_selection_removes_the_media_without_resolving() -> None:
    repository = owned()
    resolver = ScriptedResolver([])

    outcomes = await service(repository).resolve_scene(
        SCOPE, [media_request(selection=MediaSelection(kind="none"))], JOB, cast("MediaResolver", resolver)
    )

    assert outcomes[0].status == "removed"
    assert repository.records[(SCENE_ID, "m1")].status == "removed"
    assert resolver.calls == []


async def test_a_sequence_records_its_poster_for_previews() -> None:
    repository = owned()
    reference = seeded_sequence(repository, STOCK)
    resolver = ScriptedResolver([resolved(reference, STOCK)])

    await service(repository).resolve_scene(SCOPE, [media_request(role="b-roll")], JOB, cast("MediaResolver", resolver))

    record = repository.records[(SCENE_ID, "m1")]
    assert record.sequence_asset_id == reference.asset_id
    assert record.asset_id is not None
    assert repository.assets_by_id[record.asset_id].kind == AssetKind.SCENE_IMAGE.value


async def test_scenes_of_other_users_are_refused() -> None:
    repository = owned()

    with pytest.raises(JobMediaNotFoundError):
        await service(repository).resolve_scene(
            SceneScope(OTHER_ID, JOB_ID, SCENE_ID, "intro"), [media_request()], JOB, cast("MediaResolver", None)
        )
    with pytest.raises(JobMediaNotFoundError):
        await service(repository).job_media(OTHER_ID, JOB_ID)


async def test_job_media_lists_credits_previews_and_ready_assets() -> None:
    repository = owned()
    stock = seeded_image(repository, STOCK)
    generated = seeded_sequence(repository, GENERATED)
    repository.scene_keys[SCENE_ID] = ("intro", 0)
    resolver = ScriptedResolver([resolved(stock, STOCK), resolved(generated, GENERATED)])
    scene_media = service(repository)
    requests = [media_request(role="photo"), media_request(role="b-roll", request_id="m2")]
    await scene_media.resolve_scene(SCOPE, requests, JOB, cast("MediaResolver", resolver))

    view = await scene_media.job_media(USER_ID, JOB_ID)
    references = await scene_media.ready_assets(USER_ID, JOB_ID)
    counts = await scene_media.disclosure_counts(USER_ID, JOB_ID)

    assert view.credits == ["Photo by A on Pexels"]
    assert [link.text for link in view.attribution_links] == ["Photos provided by Pexels"]
    first, second = view.items
    assert (first.kind, first.ai_generated, first.scene_id) == ("image", False, "intro")
    assert first.preview_url is not None
    assert first.preview_url.startswith("https://cdn.example.test/media/u/")
    assert first.credit is not None
    assert first.credit.license_name == "Pexels License (Terms 2026-10-20)"
    assert (second.kind, second.ai_generated) == ("sequence", True)
    assert {reference.asset_id for reference in references} == {stock.asset_id, generated.asset_id}
    assert (counts.photographic_generated_images, counts.generated_clips) == (0, 1)


async def test_media_credits_list_stock_and_generated_media_once_each_for_the_owner_only() -> None:
    repository = owned()
    authored = STOCK.model_copy(update={"author_name": "A", "author_url": "https://www.pexels.com/@a"})
    upload = AssetProvenance(source=MediaSource.USER_UPLOAD, rights_attested_at=NOW)
    first_stock = seeded_image(repository, authored)
    second_stock = seeded_image(repository, authored)
    generated = seeded_sequence(repository, GENERATED)
    uploaded = seeded_image(repository, upload)
    resolver = ScriptedResolver(
        [
            resolved(first_stock, authored),
            resolved(second_stock, authored),
            resolved(generated, GENERATED),
            resolved(uploaded, upload),
        ]
    )
    scene_media = service(repository)
    requests = [media_request(role="photo", request_id=f"m{index}") for index in range(1, 5)]
    await scene_media.resolve_scene(SCOPE, requests, JOB, cast("MediaResolver", resolver))
    session = cast("AsyncSession", object())

    listed = await scene_media.media_credits(session, USER_ID, JOB_ID)

    assert [credit.model_dump(mode="json", by_alias=True) for credit in listed] == [
        {
            "provider": "pexels",
            "generated": False,
            "authorName": "A",
            "authorUrl": "https://www.pexels.com/@a",
            "pageUrl": "https://www.pexels.com/photo/42/",
            "licenseName": "Pexels License (Terms 2026-10-20)",
            "licenseUrl": "https://www.pexels.com/license/",
        },
        {
            "provider": "openai",
            "generated": True,
            "authorName": None,
            "authorUrl": None,
            "pageUrl": None,
            "licenseName": None,
            "licenseUrl": None,
        },
    ]
    serialized = "".join(credit.model_dump_json() for credit in listed)
    assert "media/u/" not in serialized
    assert "private/u/" not in serialized
    assert GENERATED.prompt_sha256 is not None
    assert GENERATED.prompt_sha256 not in serialized
    assert await scene_media.media_credits(session, OTHER_ID, JOB_ID) == []


def test_media_credits_drop_links_that_are_not_https() -> None:
    credit = media_credit_of(STOCK.model_copy(update={"author_url": "http://insecure.example/a"}))

    assert credit is not None
    assert credit.author_url is None
    assert credit.page_url == "https://www.pexels.com/photo/42/"
    assert media_credit_of(AssetProvenance(source=MediaSource.USER_UPLOAD, rights_attested_at=NOW)) is None


async def test_generated_image_counts_and_resets_are_owner_scoped() -> None:
    repository = owned()
    repository.generated_count = 3
    scene_media = service(repository)
    await scene_media.resolve_scene(
        SCOPE,
        [media_request()],
        JOB,
        cast("MediaResolver", ScriptedResolver([MediaFallback("m1", FallbackCode.NO_SOURCE, 0, 0)])),
    )

    assert await scene_media.generated_images(USER_ID, JOB_ID) == 3
    assert await scene_media.reset(USER_ID, SCENE_ID, "m1")
    assert repository.records[(SCENE_ID, "m1")].status == "pending"
    assert not await scene_media.reset(OTHER_ID, SCENE_ID, "m1")
    with pytest.raises(JobMediaNotFoundError):
        await scene_media.generated_images(OTHER_ID, JOB_ID)


@dataclass
class ScriptedSafety:
    text_verdict: SafetyVerdict = field(default_factory=lambda: verdict(Decision.ALLOW))
    upload_verdict: SafetyVerdict = field(default_factory=lambda: verdict(Decision.ALLOW))
    texts: list[TextSubject] = field(default_factory=list[TextSubject])
    uploads: list[tuple[ImageSubject, str, bool]] = field(default_factory=list[tuple[ImageSubject, str, bool]])
    likeness: list[str | None] = field(default_factory=list[str | None])

    async def check_text(self, subject: TextSubject) -> SafetyVerdict:
        self.texts.append(subject)
        return self.text_verdict

    async def screen_upload(
        self, subject: ImageSubject, data: bytes, media_type: str, *, is_image: bool
    ) -> SafetyVerdict:
        del data
        self.uploads.append((subject, media_type, is_image))
        return self.upload_verdict

    async def record_likeness(
        self, subject: TextSubject, verdict_: LikenessVerdict, *, provider: str | None = None, latency_ms: int = 0
    ) -> SafetyVerdict:
        del subject, latency_ms
        self.likeness.append(provider)
        return verdict(Decision.ALLOW if verdict_.allowed else Decision.BLOCK, "policy_likeness")


def switches(**overrides: bool) -> SwitchSource:
    values = MediaSwitches(**overrides)

    async def read() -> MediaSwitches:
        return values

    return read


def stock_service(
    safety: ScriptedSafety, *, providers: list[FakeStockProvider] | None = None, **flags: bool
) -> StockSearchService:
    catalog = StockCatalog(providers if providers is not None else [FakeStockProvider(), FakeStockProvider("pexels")])
    return StockSearchService(catalog, cast("SafetyService", safety), switches(**flags))


QUERY = StockSearchQuery(q="mountain lake", kind="photo", orientation="landscape")


async def test_stock_search_checks_the_query_and_returns_attribution_links() -> None:
    safety = ScriptedSafety()

    result = await stock_service(safety).search(USER_ID, QUERY)

    assert result.items
    assert result.items[0].attribution.endswith("from Pixabay")
    assert [link.url for link in result.attribution_links] == ["https://pixabay.com/", "https://www.pexels.com"]
    assert safety.texts[0].subject_type.value == "stock_query"


async def test_stock_search_refuses_unsafe_or_brand_queries() -> None:
    blocked = ScriptedSafety(text_verdict=verdict(Decision.BLOCK, "moderation_violence"))
    with pytest.raises(ContentBlockedError):
        await stock_service(blocked).search(USER_ID, QUERY)

    safety = ScriptedSafety()
    with pytest.raises(ContentBlockedError):
        await stock_service(safety).search(USER_ID, StockSearchQuery(q="nike logo"))
    assert safety.likeness == ["likeness_rules"]


async def test_stock_search_is_unavailable_when_switched_off_or_unconfigured() -> None:
    with pytest.raises(MediaUnavailableError):
        await stock_service(ScriptedSafety(), stock_enabled=False).search(USER_ID, QUERY)
    with pytest.raises(StockSearchUnavailableError):
        await stock_service(ScriptedSafety(), providers=[]).search(USER_ID, QUERY)
    failing = [FakeStockProvider(unavailable=True)]
    with pytest.raises(StockSearchUnavailableError):
        await stock_service(ScriptedSafety(), providers=failing).search(USER_ID, QUERY)


async def test_stock_items_are_resolved_or_not_found() -> None:
    stock = stock_service(ScriptedSafety())

    found = await stock.resolve(USER_ID, StockResolveRequest(provider="pexels", stock_id="123", kind="photo"))

    assert (found.item.provider, found.item.stock_id) == ("pexels", "123")
    assert [link.provider for link in found.attribution_links] == ["pexels"]
    with pytest.raises(StockItemNotFoundError):
        await stock.resolve(USER_ID, StockResolveRequest(provider="pexels", stock_id="abc"))
    with pytest.raises(StockItemNotFoundError):
        await stock_service(ScriptedSafety(), providers=[FakeStockProvider()]).resolve(
            USER_ID, StockResolveRequest(provider="pexels", stock_id="1")
        )


def png(width: int = 400, height: int = 300) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 120, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


@dataclass
class RecordingStore:
    items: list[MediaItem] = field(default_factory=list[MediaItem])
    repository: FakeSceneMediaRepository = field(default_factory=FakeSceneMediaRepository)

    async def save(self, item: MediaItem) -> SceneAssetRef:
        self.items.append(item)
        variants: dict[AspectName, UUID] = {}
        for aspect in item.stills:
            view = asset_view(AssetKind.SCENE_IMAGE, f"media/u/{USER_ID}/scene-media/x/{aspect.replace(':', 'x')}.webp")
            self.repository.add_asset(asset_row(view, None, "user_upload"))
            variants[aspect] = view.id
        primary = next(iter(variants.values()))
        return SceneAssetRef(
            asset_id=primary,
            kind="image",
            role=item.role,
            alt_text=item.alt_text,
            variants=variants,
        )


def upload_service(
    safety: ScriptedSafety, store: RecordingStore, *, max_bytes: int = UPLOAD_LIMIT, **flags: bool
) -> SceneUploadService:
    async def limit() -> int:
        return max_bytes

    return SceneUploadService(
        store=cast("SceneMediaStore", store),
        safety=cast("SafetyService", safety),
        delivery=cast("MediaDelivery", FakeDelivery()),
        switches=switches(**flags),
        transaction=fake_transaction,
        max_bytes=limit,
        repository=store.repository,
    )


async def test_the_upload_limit_comes_from_the_runtime_setting_and_needs_uploads_on() -> None:
    assert await upload_service(ScriptedSafety(), RecordingStore(), max_bytes=2_000_000).upload_limit() == 2_000_000
    with pytest.raises(ImageUploadsUnavailableError):
        await upload_service(ScriptedSafety(), RecordingStore(), uploads_enabled=False).upload_limit()
    with pytest.raises(MediaUnavailableError):
        await upload_service(ScriptedSafety(), RecordingStore(), enabled=False).upload_limit()


async def test_an_upload_above_the_configured_limit_is_refused_before_scanning() -> None:
    safety, store = ScriptedSafety(), RecordingStore()
    image = png()

    with pytest.raises(SceneUploadTooLargeError):
        await upload_service(safety, store, max_bytes=len(image) - 1).upload(USER_ID, image, rights_attested=True)

    assert safety.uploads == []
    assert store.items == []


async def test_an_attested_upload_is_scanned_and_stored_for_every_aspect() -> None:
    safety, store = ScriptedSafety(), RecordingStore()

    view = await upload_service(safety, store).upload(USER_ID, png(), rights_attested=True)

    subject, media_type, is_image = safety.uploads[0]
    assert (subject.subject_type.value, subject.user_id, media_type, is_image) == (
        "scene_image",
        USER_ID,
        "image/png",
        True,
    )
    item = store.items[0]
    assert set(item.stills) == {"16:9", "9:16", "1:1"}
    assert item.provenance.source is MediaSource.USER_UPLOAD
    assert item.provenance.rights_attested_at is not None
    assert item.original is not None
    assert item.original.media_type == "image/png"
    assert set(view.variants) == {"16:9", "9:16", "1:1"}
    assert view.preview_url.startswith("https://cdn.example.test/media/u/")


async def test_uploads_need_rights_switches_and_a_real_image() -> None:
    with pytest.raises(RightsAttestationRequiredError):
        await upload_service(ScriptedSafety(), RecordingStore()).upload(USER_ID, png(), rights_attested=False)
    with pytest.raises(ImageUploadsUnavailableError):
        await upload_service(ScriptedSafety(), RecordingStore(), uploads_enabled=False).upload(
            USER_ID, png(), rights_attested=True
        )
    with pytest.raises(MediaUnavailableError):
        await upload_service(ScriptedSafety(), RecordingStore(), enabled=False).upload(
            USER_ID, png(), rights_attested=True
        )
    safety = ScriptedSafety()
    with pytest.raises(SceneUploadInvalidError):
        await upload_service(safety, RecordingStore()).upload(USER_ID, b"%PDF-1.7 not an image", rights_attested=True)
    assert safety.uploads[0][1:] == ("application/octet-stream", False)


async def test_a_blocked_upload_is_never_stored() -> None:
    store = RecordingStore()
    safety = ScriptedSafety(upload_verdict=verdict(Decision.BLOCK, "upload_malware_detected"))

    with pytest.raises(Exception, match="malware") as raised:
        await upload_service(safety, store).upload(USER_ID, png(), rights_attested=True)

    assert getattr(raised.value, "code", None) == "upload_malware_detected"
    assert store.items == []


def test_image_types_are_sniffed_from_their_signature() -> None:
    assert sniff_image_type(png()) == "image/png"
    assert sniff_image_type(webp_frame("x")) == "image/webp"
    assert sniff_image_type(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert sniff_image_type(b"GIF89a") is None


async def test_media_usage_is_summed_by_kind() -> None:
    repository = FakeSceneMediaRepository(
        usage=[
            UsageAggregate("openai", "generated_image", 4, 160_000),
            UsageAggregate("pixabay", "stock_search", 10, 0),
        ]
    )

    view = await MediaUsageService(fake_transaction, repository).usage(7, now=NOW)

    assert (view.generated_images, view.stock_searches, view.cost_micros_usd) == (4, 10, 160_000)
    assert view.since == NOW - timedelta(days=7)
    assert repository.since == [NOW - timedelta(days=7)]
