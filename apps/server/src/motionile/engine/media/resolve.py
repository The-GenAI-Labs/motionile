import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Final
from uuid import UUID

import structlog

from motionile.engine.ai.job_options import DEFAULT_VIDEO_TYPE, AspectName
from motionile.engine.ai.llm.images import (
    GeneratedImage,
    ImageBlockedError,
    ImageGenerationError,
    ImageRequest,
    safety_identifier,
)
from motionile.engine.ai.llm.models import CallContext
from motionile.engine.ai.storyboard_v3 import MediaRequest
from motionile.engine.media.frames import ClipExtraction, FrameSequence, FrameSequenceError, sampled_frames
from motionile.engine.media.images.base import ImageRouter
from motionile.engine.media.likeness import LikenessUnavailableError
from motionile.engine.media.policy import (
    DEFAULT_MIN_SCREEN_CONFIDENCE,
    VIDEO_ROLES,
    Finding,
    MediaOption,
    MediaSwitches,
    SourceContext,
    SourceStep,
    choose_source,
    generation_aspect,
    image_prompt,
    is_regenerable,
    minimum_size,
    prompt_sha256,
    screen_rejections,
    screening_text,
    stock_orientation,
    stock_query,
    written_image_prompt,
)
from motionile.engine.media.ports import (
    ClipExtractor,
    ImageAllowance,
    ImageScreener,
    LikenessCheck,
    LikenessRequest,
    MediaItem,
    MediaStore,
    OriginalMedia,
    QueryRequest,
    QueryWriter,
    RankRequest,
    ScreenSubject,
    StockRanker,
)
from motionile.engine.media.queries import QueryUnavailableError, WrittenQueries, accepted_queries
from motionile.engine.media.ranking import MIN_RANKED, RankUnavailableError, merged_order
from motionile.engine.media.screening import ScreenUnavailableError
from motionile.engine.media.stock.base import (
    StockError,
    StockHit,
    StockQuery,
    StockQueryInvalidError,
    attribution_text,
    license_accepted,
)
from motionile.engine.media.stock.catalog import StockCatalog
from motionile.engine.media.types import AssetProvenance, MediaSource, SceneAssetRef, ScreenResult, StockKind
from motionile.engine.media.variants import Still, UnsupportedImageError, build_variants_async, inspect_image
from motionile.engine.safety.types import (
    UNAVAILABLE_REASON,
    ContentSafety,
    ImageSubject,
    SafetyVerdict,
    SubjectType,
    TextSubject,
)

logger = structlog.get_logger(__name__)

WEBP_MEDIA_TYPE: Final = "image/webp"
DEFAULT_CLIP_SIZES: Final[Mapping[AspectName, tuple[int, int]]] = {
    "16:9": (1280, 720),
    "9:16": (720, 1280),
    "1:1": (720, 720),
}
GENERATION_ATTEMPTS: Final = 2
SCREEN_KEY_CHARS: Final = 16


class FallbackCode(StrEnum):
    MEDIA_DISABLED = "media_disabled"
    NOT_REQUESTED = "media_not_requested"
    NO_SOURCE = "no_source"
    PROMPT_REFUSED = "prompt_refused"
    LIKENESS_REFUSED = "likeness_refused"
    SAFETY_UNAVAILABLE = "safety_unavailable"
    GENERATION_LIMIT = "generation_limit"
    GENERATION_BLOCKED = "generation_blocked"
    GENERATION_UNAVAILABLE = "generation_unavailable"
    IMAGE_REJECTED = "image_rejected"
    IMAGE_INVALID = "image_invalid"
    STOCK_UNAVAILABLE = "stock_unavailable"
    STOCK_NO_MATCH = "stock_no_match"
    STOCK_NOT_FOUND = "stock_not_found"
    UPLOAD_NOT_FOUND = "upload_not_found"
    CLIP_UNAVAILABLE = "clip_unavailable"
    NEEDS_PEOPLE = "needs_people"


@dataclass(frozen=True, slots=True)
class MediaJob:
    user_id: UUID
    job_id: UUID | None
    scene_id: str
    scene_duration_ms: int
    call_key: str
    option: MediaOption = "auto"
    promotional: bool = False
    palette: tuple[str, ...] = ()
    render_fps: int = 30
    language: str = "en"
    video_type: str = DEFAULT_VIDEO_TYPE
    narration: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class ResolverConfig:
    switches: MediaSwitches = field(default_factory=MediaSwitches)
    stage: str = "media"
    max_clip_ms: int = 8_000
    stock_candidates: int = 3
    rank_candidates: int = 4
    rank_thumbnail_width: int = 320
    max_screened_frames: int = 3
    frame_sample_every_ms: int = 1_000
    min_screen_confidence: float = DEFAULT_MIN_SCREEN_CONFIDENCE
    clip_sizes: Mapping[AspectName, tuple[int, int]] = field(default_factory=lambda: dict(DEFAULT_CLIP_SIZES))


@dataclass(frozen=True, slots=True)
class MediaDependencies:
    safety: ContentSafety
    likeness: LikenessCheck
    screener: ImageScreener
    store: MediaStore
    allowance: ImageAllowance
    images: ImageRouter | None = None
    stock: StockCatalog | None = None
    clips: ClipExtractor | None = None
    queries: QueryWriter | None = None
    ranker: StockRanker | None = None


@dataclass(frozen=True, slots=True)
class ResolvedMedia:
    request_id: str
    source: MediaSource
    asset: SceneAssetRef
    provenance: AssetProvenance
    attribution: str | None
    generated_images: int
    cost_micros_usd: int


@dataclass(frozen=True, slots=True)
class MediaFallback:
    request_id: str
    code: FallbackCode
    generated_images: int
    cost_micros_usd: int


@dataclass(slots=True)
class Tally:
    generated_images: int = 0
    cost_micros_usd: int = 0

    def add(self, image: GeneratedImage) -> None:
        self.generated_images += 1
        self.cost_micros_usd += image.cost_micros_usd


@dataclass(frozen=True, slots=True)
class Rejected:
    code: FallbackCode
    findings: tuple[Finding, ...] = ()


@dataclass(slots=True)
class Viewed:
    shown: list[tuple[StockHit, bytes]] = field(default_factory=list[tuple[StockHit, bytes]])
    unseen: list[StockHit] = field(default_factory=list[StockHit])
    blocked: list[StockHit] = field(default_factory=list[StockHit])


@dataclass(frozen=True, slots=True)
class Attempt:
    request: MediaRequest
    job: MediaJob
    photographic: bool
    tally: Tally
    queries: WrittenQueries | None = None


type StepOutcome = ResolvedMedia | FallbackCode


def verdict_code(verdict: SafetyVerdict) -> FallbackCode | None:
    if verdict.allowed:
        return None
    if verdict.reason_code == UNAVAILABLE_REASON:
        return FallbackCode.SAFETY_UNAVAILABLE
    return FallbackCode.PROMPT_REFUSED


def stock_kind_for(request: MediaRequest, step: SourceStep) -> StockKind:
    if step == "stock_video" or (step == "stock_pick" and request.role in VIDEO_ROLES):
        return "video"
    return "photo"


def poster(sequence: FrameSequence) -> Still:
    return Still(data=sequence.frames[0], width=sequence.width, height=sequence.height)


def evenly_picked[T](items: Sequence[T], count: int) -> list[T]:
    if len(items) <= count:
        return list(items)
    if count <= 1:
        return [items[0]]
    step = (len(items) - 1) / (count - 1)
    return [items[round(index * step)] for index in range(count)]


class MediaResolver:
    def __init__(self, dependencies: MediaDependencies, config: ResolverConfig | None = None) -> None:
        self._deps = dependencies
        self._config = config or ResolverConfig()

    async def resolve(self, request: MediaRequest, job: MediaJob) -> ResolvedMedia | MediaFallback:
        context = SourceContext(job.option, job.promotional, self._config.switches)
        plan = choose_source(request, context)
        attempt = Attempt(request, job, plan.photographic, Tally())
        if not plan.steps:
            return self._fallback(attempt, FallbackCode(plan.reason or FallbackCode.NO_SOURCE))
        refused = await self._prechecks(attempt, plan.steps)
        if refused is not None:
            return self._fallback(attempt, refused)
        attempt = replace(attempt, queries=await self._write_queries(attempt, plan.steps))
        last = FallbackCode.NO_SOURCE
        for step in plan.steps:
            outcome = await self._run(step, attempt)
            if isinstance(outcome, ResolvedMedia):
                return outcome
            last = outcome
        return self._fallback(attempt, last)

    def _fallback(self, attempt: Attempt, code: FallbackCode) -> MediaFallback:
        logger.info("media.fallback", request_id=attempt.request.id, scene_id=attempt.job.scene_id, code=code.value)
        return MediaFallback(
            request_id=attempt.request.id,
            code=code,
            generated_images=attempt.tally.generated_images,
            cost_micros_usd=attempt.tally.cost_micros_usd,
        )

    def _context(self, attempt: Attempt, suffix: str) -> CallContext:
        job = attempt.job
        return CallContext(
            user_id=job.user_id,
            job_id=job.job_id,
            stage=self._config.stage,
            call_key=f"{job.call_key}:{job.scene_id}:{attempt.request.id}:{suffix}",
        )

    async def _prechecks(self, attempt: Attempt, steps: Sequence[SourceStep]) -> FallbackCode | None:
        if steps == ("upload",):
            return None
        text = screening_text(attempt.request)
        subject_type = SubjectType.GENERATION_PROMPT if "generate" in steps else SubjectType.STOCK_QUERY
        job = attempt.job
        verdict = await self._deps.safety.check_text(
            TextSubject(subject_type=subject_type, text=text, user_id=job.user_id, job_id=job.job_id)
        )
        refused = verdict_code(verdict)
        if refused is not None:
            return refused
        likeness_request = LikenessRequest(
            text=text, subject="media_request", role=attempt.request.role, promotional=job.promotional
        )
        try:
            likeness = await self._deps.likeness.check(likeness_request, self._context(attempt, "likeness"))
        except LikenessUnavailableError:
            return FallbackCode.SAFETY_UNAVAILABLE
        return None if likeness.allowed else FallbackCode.LIKENESS_REFUSED

    async def _write_queries(self, attempt: Attempt, steps: Sequence[SourceStep]) -> WrittenQueries | None:
        writer = self._deps.queries
        if writer is None or not {"generate", "stock_photo", "stock_video"} & set(steps):
            return None
        job = attempt.job
        request = QueryRequest(
            media=attempt.request,
            language=job.language,
            video_type=job.video_type,
            promotional=job.promotional,
            palette=job.palette,
            narration=job.narration,
        )
        try:
            return accepted_queries(await writer.plan(request, self._context(attempt, "queries")))
        except QueryUnavailableError as error:
            logger.info("media.queries_unavailable", request_id=attempt.request.id, reason=error.reason)
            return None

    async def _run(self, step: SourceStep, attempt: Attempt) -> StepOutcome:
        if step == "generate":
            return await self._generate(attempt)
        if step == "upload":
            return await self._upload(attempt)
        if step == "stock_pick":
            return await self._stock_pick(attempt)
        return await self._stock_search(attempt, stock_kind_for(attempt.request, step))

    async def _moderate(
        self, attempt: Attempt, data: bytes, media_type: str, subject_type: SubjectType, *, own_generator: bool
    ) -> Rejected | None:
        job = attempt.job
        subject = ImageSubject(
            subject_type=subject_type, user_id=job.user_id, job_id=job.job_id, own_generator=own_generator
        )
        verdict = await self._deps.safety.check_image(subject, data, media_type)
        if verdict.allowed:
            return None
        unavailable = verdict.reason_code == UNAVAILABLE_REASON
        return Rejected(FallbackCode.SAFETY_UNAVAILABLE if unavailable else FallbackCode.IMAGE_REJECTED)

    async def _check_image(
        self, attempt: Attempt, data: bytes, media_type: str, source: MediaSource, subject_type: SubjectType
    ) -> ScreenResult | Rejected:
        moderated = await self._moderate(
            attempt, data, media_type, subject_type, own_generator=source is MediaSource.GENERATED
        )
        if moderated is not None:
            return moderated
        screen_subject = ScreenSubject(role=attempt.request.role, source=source, request_id=attempt.request.id)
        screen_context = self._context(attempt, f"screen:{hashlib.sha256(data).hexdigest()[:SCREEN_KEY_CHARS]}")
        try:
            result = await self._deps.screener.screen(data, screen_subject, screen_context)
        except ScreenUnavailableError:
            return Rejected(FallbackCode.SAFETY_UNAVAILABLE)
        findings = screen_rejections(
            result, source, promotional=attempt.job.promotional, min_confidence=self._config.min_screen_confidence
        )
        if findings:
            logger.info("media.screen_rejected", request_id=attempt.request.id, findings=list(findings))
            return Rejected(FallbackCode.IMAGE_REJECTED, findings)
        return result

    async def _generate(self, attempt: Attempt) -> StepOutcome:
        router = self._deps.images
        if router is None or not router.configured:
            return FallbackCode.GENERATION_UNAVAILABLE
        if attempt.queries is not None and attempt.queries.needs_people:
            return FallbackCode.NEEDS_PEOPLE
        outcome: StepOutcome | Rejected = FallbackCode.GENERATION_UNAVAILABLE
        for index in range(GENERATION_ATTEMPTS):
            outcome = await self._generate_once(attempt, router, index)
            if not (isinstance(outcome, Rejected) and is_regenerable(outcome.findings)):
                break
        return outcome.code if isinstance(outcome, Rejected) else outcome

    async def _generate_once(self, attempt: Attempt, router: ImageRouter, index: int) -> StepOutcome | Rejected:
        request, job = attempt.request, attempt.job
        if not await self._deps.allowance.take(job.user_id, job.job_id):
            return FallbackCode.GENERATION_LIMIT
        written = attempt.queries.generation_prompt if attempt.queries is not None else None
        strict = index > 0
        prompt = (
            written_image_prompt(written, request, strict=strict)
            if written is not None
            else image_prompt(request, palette=job.palette, strict=strict)
        )
        image_request = ImageRequest(
            prompt=prompt,
            aspect=generation_aspect(request.aspects),
            photographic=attempt.photographic,
            safety_identifier=safety_identifier(job.user_id),
        )
        try:
            image = await router.generate(image_request, self._context(attempt, f"generate:{index}"))
        except ImageBlockedError:
            return FallbackCode.GENERATION_BLOCKED
        except ImageGenerationError:
            return FallbackCode.GENERATION_UNAVAILABLE
        attempt.tally.add(image)
        checked = await self._check_image(
            attempt, image.data, image.media_type, MediaSource.GENERATED, SubjectType.IMAGE_GENERATED
        )
        if isinstance(checked, Rejected):
            return checked
        provenance = AssetProvenance(
            source=MediaSource.GENERATED,
            provider=image.provider,
            model=image.model,
            prompt_sha256=prompt_sha256(prompt),
            photographic=attempt.photographic,
            screening=checked,
        )
        stored = await self._store_still(attempt, image.data, image.media_type, provenance)
        if isinstance(stored, FallbackCode):
            return stored
        return self._resolved(attempt, MediaSource.GENERATED, stored, provenance, None)

    async def _store_still(
        self, attempt: Attempt, data: bytes, media_type: str, provenance: AssetProvenance
    ) -> SceneAssetRef | FallbackCode:
        request = attempt.request
        try:
            stills = await build_variants_async(data, request.aspects)
        except UnsupportedImageError:
            return FallbackCode.IMAGE_INVALID
        item = MediaItem(
            user_id=attempt.job.user_id,
            job_id=attempt.job.job_id,
            scene_id=attempt.job.scene_id,
            request_id=request.id,
            role=request.role,
            alt_text=request.alt_text,
            provenance=provenance,
            original=OriginalMedia(data=data, media_type=media_type),
            stills=stills,
        )
        return await self._deps.store.save(item)

    def _resolved(
        self,
        attempt: Attempt,
        source: MediaSource,
        asset: SceneAssetRef,
        provenance: AssetProvenance,
        attribution: str | None,
    ) -> ResolvedMedia:
        return ResolvedMedia(
            request_id=attempt.request.id,
            source=source,
            asset=asset,
            provenance=provenance,
            attribution=attribution,
            generated_images=attempt.tally.generated_images,
            cost_micros_usd=attempt.tally.cost_micros_usd,
        )

    async def _upload(self, attempt: Attempt) -> StepOutcome:
        asset_id = attempt.request.selection.asset_id
        if asset_id is None:
            return FallbackCode.UPLOAD_NOT_FOUND
        stored = await self._deps.store.existing(attempt.job.user_id, asset_id)
        if stored is None or stored.provenance.source is not MediaSource.USER_UPLOAD:
            return FallbackCode.UPLOAD_NOT_FOUND
        asset = stored.asset.model_copy(update={"role": attempt.request.role, "alt_text": attempt.request.alt_text})
        return self._resolved(attempt, MediaSource.USER_UPLOAD, asset, stored.provenance, None)

    def _stock_query(self, attempt: Attempt, kind: StockKind) -> StockQuery | None:
        request = attempt.request
        min_width, min_height = minimum_size(request.aspects)
        written = attempt.queries.stock_query if attempt.queries is not None else None
        try:
            return StockQuery(
                text=written if written is not None else stock_query(request),
                kind=kind,
                orientation=stock_orientation(request.aspects),
                min_width=min_width,
                min_height=min_height,
            )
        except StockQueryInvalidError:
            return None

    async def _stock_search(self, attempt: Attempt, kind: StockKind) -> StepOutcome:
        catalog = self._deps.stock
        if catalog is None or not catalog.configured:
            return FallbackCode.STOCK_UNAVAILABLE
        if kind == "video" and self._deps.clips is None:
            return FallbackCode.CLIP_UNAVAILABLE
        query = self._stock_query(attempt, kind)
        if query is None:
            return FallbackCode.STOCK_NO_MATCH
        result = await catalog.search(query, self._context(attempt, f"search:{kind}"))
        if not result.hits:
            return (
                FallbackCode.STOCK_UNAVAILABLE if result.failed and not result.searched else FallbackCode.STOCK_NO_MATCH
            )
        last = FallbackCode.STOCK_NO_MATCH
        ranked = await self._ranked(attempt, result.hits) if kind == "photo" else list(result.hits)
        for hit in ranked[: self._config.stock_candidates]:
            outcome = await self._use_hit(attempt, hit, query.min_width)
            if isinstance(outcome, ResolvedMedia):
                return outcome
            last = outcome
        return last

    async def _ranked(self, attempt: Attempt, hits: Sequence[StockHit]) -> list[StockHit]:
        pool = list(hits[: self._config.rank_candidates])
        if self._deps.ranker is None or len(pool) < MIN_RANKED:
            return list(hits)
        viewed = await self._view(attempt, pool)
        order = await self._rank_order(attempt, [thumbnail for _, thumbnail in viewed.shown])
        shown = [viewed.shown[index][0] for index in order]
        return [*shown, *viewed.unseen, *viewed.blocked, *hits[len(pool) :]]

    async def _view(self, attempt: Attempt, pool: Sequence[StockHit]) -> Viewed:
        viewed = Viewed()
        for hit in pool:
            thumbnail = await self._thumbnail(hit)
            if thumbnail is None:
                viewed.unseen.append(hit)
                continue
            data, media_type = thumbnail
            rejected = await self._moderate(attempt, data, media_type, SubjectType.IMAGE_STOCK, own_generator=False)
            if rejected is None:
                viewed.shown.append((hit, data))
            else:
                viewed.blocked.append(hit)
        return viewed

    async def _thumbnail(self, hit: StockHit) -> tuple[bytes, str] | None:
        catalog = self._deps.stock
        provider = catalog.provider(hit.candidate.provider) if catalog is not None else None
        if provider is None:
            return None
        try:
            download = await provider.download(hit, min_width=self._config.rank_thumbnail_width)
            return download.data, inspect_image(download.data).media_type
        except (StockError, UnsupportedImageError):
            return None

    async def _rank_order(self, attempt: Attempt, thumbnails: Sequence[bytes]) -> list[int]:
        ranker = self._deps.ranker
        if ranker is None or len(thumbnails) < MIN_RANKED:
            return list(range(len(thumbnails)))
        job = attempt.job
        request = RankRequest(
            media=attempt.request, language=job.language, video_type=job.video_type, promotional=job.promotional
        )
        try:
            order = await ranker.rank(request, thumbnails, self._context(attempt, "rank"))
        except RankUnavailableError as error:
            logger.info("media.rank_unavailable", request_id=attempt.request.id, reason=error.reason)
            return list(range(len(thumbnails)))
        return merged_order([index + 1 for index in order], len(thumbnails))

    async def _stock_pick(self, attempt: Attempt) -> StepOutcome:
        catalog = self._deps.stock
        selection = attempt.request.selection
        if catalog is None or selection.provider is None or selection.stock_id is None:
            return FallbackCode.STOCK_UNAVAILABLE
        provider = catalog.provider(selection.provider)
        if provider is None:
            return FallbackCode.STOCK_UNAVAILABLE
        kind = stock_kind_for(attempt.request, "stock_pick")
        if kind == "video" and self._deps.clips is None:
            return FallbackCode.CLIP_UNAVAILABLE
        try:
            hit = await provider.lookup(kind, selection.stock_id)
        except StockError:
            return FallbackCode.STOCK_UNAVAILABLE
        if hit is None or not license_accepted(hit.candidate):
            return FallbackCode.STOCK_NOT_FOUND
        min_width, _ = minimum_size(attempt.request.aspects)
        return await self._use_hit(attempt, hit, min_width)

    async def _use_hit(self, attempt: Attempt, hit: StockHit, min_width: int) -> StepOutcome:
        catalog = self._deps.stock
        provider = catalog.provider(hit.candidate.provider) if catalog is not None else None
        if provider is None:
            return FallbackCode.STOCK_UNAVAILABLE
        try:
            download = await provider.download(hit, min_width=min_width)
        except StockError:
            return FallbackCode.STOCK_UNAVAILABLE
        if hit.candidate.kind == "video":
            return await self._use_clip(attempt, hit, download.data)
        return await self._use_photo(attempt, hit, download.data)

    def _stock_provenance(self, hit: StockHit, screening: ScreenResult) -> AssetProvenance:
        candidate = hit.candidate
        return AssetProvenance(
            source=MediaSource.STOCK,
            provider=candidate.provider,
            stock_id=candidate.stock_id,
            page_url=candidate.page_url,
            license_name=candidate.license_name,
            license_url=candidate.license_url,
            attribution_text=attribution_text(candidate),
            author_name=candidate.author_name,
            author_url=candidate.author_url,
            screening=screening,
        )

    async def _use_photo(self, attempt: Attempt, hit: StockHit, data: bytes) -> StepOutcome:
        try:
            facts = inspect_image(data)
        except UnsupportedImageError:
            return FallbackCode.IMAGE_INVALID
        checked = await self._check_image(attempt, data, facts.media_type, MediaSource.STOCK, SubjectType.IMAGE_STOCK)
        if isinstance(checked, Rejected):
            return checked.code
        provenance = self._stock_provenance(hit, checked)
        stored = await self._store_still(attempt, data, facts.media_type, provenance)
        if isinstance(stored, FallbackCode):
            return stored
        return self._resolved(attempt, MediaSource.STOCK, stored, provenance, provenance.attribution_text)

    async def _extract(self, attempt: Attempt, clip: bytes) -> dict[AspectName, FrameSequence] | None:
        extractor = self._deps.clips
        if extractor is None:
            return None
        max_ms = min(attempt.job.scene_duration_ms, self._config.max_clip_ms)
        aspect = generation_aspect(attempt.request.aspects)
        width, height = self._config.clip_sizes[aspect]
        try:
            extraction = ClipExtraction(fps=attempt.job.render_fps, width=width, height=height, max_ms=max_ms)
            return {aspect: await extractor.extract(clip, extraction)}
        except FrameSequenceError:
            return None

    async def _moderate_frame(self, attempt: Attempt, frame: bytes) -> Rejected | None:
        return await self._moderate(attempt, frame, WEBP_MEDIA_TYPE, SubjectType.CLIP_FRAME, own_generator=False)

    async def _check_frames(self, attempt: Attempt, sequences: Sequence[FrameSequence]) -> ScreenResult | Rejected:
        every_ms = self._config.frame_sample_every_ms
        primary = sampled_frames(sequences[0], every_ms=every_ms)
        screened = {index for index, _ in evenly_picked(primary, self._config.max_screened_frames)}
        result: ScreenResult | None = None
        for index, frame in primary:
            if index not in screened:
                rejected = await self._moderate_frame(attempt, frame)
                if rejected is not None:
                    return rejected
                continue
            checked = await self._check_image(
                attempt, frame, WEBP_MEDIA_TYPE, MediaSource.STOCK, SubjectType.CLIP_FRAME
            )
            if isinstance(checked, Rejected):
                return checked
            result = checked
        for sequence in sequences[1:]:
            for _, frame in sampled_frames(sequence, every_ms=every_ms):
                rejected = await self._moderate_frame(attempt, frame)
                if rejected is not None:
                    return rejected
        return result if result is not None else Rejected(FallbackCode.CLIP_UNAVAILABLE)

    async def _use_clip(self, attempt: Attempt, hit: StockHit, clip: bytes) -> StepOutcome:
        sequences = await self._extract(attempt, clip)
        if not sequences:
            return FallbackCode.CLIP_UNAVAILABLE
        checked = await self._check_frames(attempt, list(sequences.values()))
        if isinstance(checked, Rejected):
            return checked.code
        provenance = self._stock_provenance(hit, checked)
        request = attempt.request
        item = MediaItem(
            user_id=attempt.job.user_id,
            job_id=attempt.job.job_id,
            scene_id=attempt.job.scene_id,
            request_id=request.id,
            role=request.role,
            alt_text=request.alt_text,
            provenance=provenance,
            original=OriginalMedia(data=clip, media_type="video/mp4"),
            stills={aspect: poster(sequence) for aspect, sequence in sequences.items()},
            sequences=sequences,
        )
        asset = await self._deps.store.save(item)
        return self._resolved(attempt, MediaSource.STOCK, asset, provenance, provenance.attribution_text)
