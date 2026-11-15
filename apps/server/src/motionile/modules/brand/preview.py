import hashlib
import struct
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Final, Protocol
from uuid import UUID

import structlog

from motionile.core.clock import Clock
from motionile.core.storage.base import Storage
from motionile.engine.ai.scenes.composer import ComposableScene, compose
from motionile.engine.ai.scenes.style_tokens import DEFAULT_STYLE_TOKENS
from motionile.engine.audio.narration_models import NarrationDocument, NarrationScene
from motionile.engine.brand import BrandTokens
from motionile.engine.render.media import BRAND_INTRO_SCENE_ID, BRAND_OUTRO_SCENE_ID
from motionile.engine.render.models import Aspect
from motionile.modules.brand.exceptions import (
    BrandPreviewNotFoundError,
    BrandPreviewPendingError,
    BrandPreviewUnavailableError,
    BrandProfileNotFoundError,
)
from motionile.modules.brand.preview_state import PendingPreview, PreviewState, PreviewStates, StoredStill
from motionile.modules.brand.schemas import (
    BrandPreviewAspect,
    BrandPreviewScene,
    BrandPreviewStillView,
    BrandPreviewView,
)
from motionile.modules.brand.service import ResolvedBrand
from motionile.modules.media import (
    CapturedFrame,
    FrameSample,
    StillCaptureError,
    StillRequest,
    brand_preview_prefix,
    brand_preview_still_key,
)

PREVIEW_VERSION: Final = "brand-preview@1"
PREVIEW_TITLE: Final = "Brand preview"
PREVIEW_ASPECTS: Final[tuple[Aspect, ...]] = (Aspect.LANDSCAPE, Aspect.PORTRAIT, Aspect.SQUARE)
SAMPLE_PERCENT: Final = 75
PNG_CONTENT_TYPE: Final = "image/png"
PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
PNG_SIZE_SLICE: Final = slice(16, 24)
SEED_MASK: Final = 0x7FFFFFFF
SEED_HEX_DIGITS: Final = 8
UUID_HEX_DIGITS: Final = 32
FAILED_CODE: Final = "brand_preview_failed"
EXPIRED_CODE: Final = "brand_preview_expired"
FINISHED_TTL: Final = timedelta(hours=24)
SCENE_NAMES: Final[Mapping[str, BrandPreviewScene]] = {
    BRAND_INTRO_SCENE_ID: "intro",
    BRAND_OUTRO_SCENE_ID: "endCard",
}

logger = structlog.get_logger(__name__)


class BrandResolver(Protocol):
    async def resolve_for_job(self, user_id: UUID, brand_profile_id: UUID | None) -> ResolvedBrand | None: ...


class StillCapture(Protocol):
    async def capture(self, request: StillRequest) -> list[CapturedFrame]: ...


type EnqueuePreview = Callable[[UUID, UUID, UUID], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class PreviewStoryboard:
    title: str
    language: str
    aspects: tuple[str, ...]
    scenes: tuple[ComposableScene, ...] = ()


def preview_scene_ids(tokens: BrandTokens) -> tuple[str, ...]:
    leading = (BRAND_INTRO_SCENE_ID,) if tokens.intro.enabled else ()
    trailing = (BRAND_OUTRO_SCENE_ID,) if tokens.end_card.enabled else ()
    return (*leading, *trailing)


def preview_id_for(user_id: UUID, profile_id: UUID, tokens: BrandTokens) -> UUID:
    digest = hashlib.sha256()
    for part in (PREVIEW_VERSION, str(user_id), str(profile_id), tokens.model_dump_json(by_alias=True)):
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    return UUID(hex=digest.hexdigest()[:UUID_HEX_DIGITS])


def preview_seed(preview_id: UUID) -> int:
    return int(preview_id.hex[:SEED_HEX_DIGITS], 16) & SEED_MASK


def silent_scene(scene_id: str, index: int, start_ms: int, duration_ms: int) -> NarrationScene:
    return NarrationScene(id=scene_id, index=index, start_ms=start_ms, duration_ms=duration_ms, text="", words=())


def preview_narration(tokens: BrandTokens) -> NarrationDocument:
    durations = {BRAND_INTRO_SCENE_ID: tokens.intro.duration_ms, BRAND_OUTRO_SCENE_ID: tokens.end_card.duration_ms}
    scenes: list[NarrationScene] = []
    start_ms = 0
    for scene_id in preview_scene_ids(tokens):
        scenes.append(silent_scene(scene_id, len(scenes), start_ms, durations[scene_id]))
        start_ms += durations[scene_id]
    return NarrationDocument(total_duration_ms=start_ms, scenes=tuple(scenes))


def preview_composition(tokens: BrandTokens, language: str) -> str:
    storyboard = PreviewStoryboard(
        title=PREVIEW_TITLE, language=language, aspects=tuple(aspect.value for aspect in PREVIEW_ASPECTS)
    )
    return compose((), storyboard, DEFAULT_STYLE_TOKENS, brand=tokens)


def preview_samples(narration: NarrationDocument) -> tuple[FrameSample, ...]:
    return tuple(
        FrameSample(scene.id, scene.start_ms + scene.duration_ms * SAMPLE_PERCENT // 100) for scene in narration.scenes
    )


def png_size(data: bytes) -> tuple[int, int]:
    if not data.startswith(PNG_SIGNATURE) or len(data) < PNG_SIZE_SLICE.stop:
        raise ValueError("the still is not a PNG image")
    width, height = struct.unpack(">II", data[PNG_SIZE_SLICE])
    return int(width), int(height)


async def single_chunk(data: bytes) -> AsyncIterator[bytes]:
    yield data


def aspect_of(value: str) -> BrandPreviewAspect:
    match value:
        case "16:9":
            return "16:9"
        case "9:16":
            return "9:16"
        case "1:1":
            return "1:1"
        case _:
            raise ValueError(f"unknown aspect {value!r}")


@dataclass(frozen=True, slots=True)
class PreviewDeps:
    brand: BrandResolver
    states: PreviewStates
    storage: Storage
    clock: Clock
    url_ttl: timedelta
    enqueue: EnqueuePreview
    pending_ttl: timedelta
    finished_ttl: timedelta = FINISHED_TTL


async def resolved_tokens(brand: BrandResolver, user_id: UUID, profile_id: UUID) -> ResolvedBrand:
    resolved = await brand.resolve_for_job(user_id, profile_id)
    if resolved is None:
        raise BrandProfileNotFoundError
    return resolved


async def surviving_brand(brand: BrandResolver, user_id: UUID, profile_id: UUID) -> ResolvedBrand | None:
    try:
        return await resolved_tokens(brand, user_id, profile_id)
    except BrandProfileNotFoundError:
        return None


class BrandPreviewService:
    def __init__(self, deps: PreviewDeps) -> None:
        self._deps = deps

    async def request(self, user_id: UUID, profile_id: UUID) -> BrandPreviewView:
        deps = self._deps
        resolved = await resolved_tokens(deps.brand, user_id, profile_id)
        scene_ids = preview_scene_ids(resolved.tokens)
        if not scene_ids:
            raise BrandPreviewUnavailableError
        preview_id = preview_id_for(user_id, profile_id, resolved.tokens)
        state = await deps.states.load(user_id, profile_id)
        if state is not None and state.preview_id == preview_id and state.status != "failed":
            return await self._view(profile_id, state, preview_id)
        pending = PendingPreview(profile_id=profile_id, preview_id=preview_id)
        if not await deps.states.claim(user_id, pending, deps.pending_ttl):
            raise BrandPreviewPendingError
        now = deps.clock.now()
        fresh = PreviewState(preview_id=preview_id, status="pending", scene_ids=scene_ids, requested_at=now)
        await deps.states.save(user_id, profile_id, fresh, deps.pending_ttl)
        try:
            await deps.enqueue(user_id, profile_id, preview_id)
        except BaseException:
            await deps.states.delete(user_id, profile_id)
            raise
        logger.info("brand.preview_requested", profile_id=str(profile_id), preview_id=str(preview_id))
        return await self._view(profile_id, fresh, preview_id)

    async def status(self, user_id: UUID, profile_id: UUID) -> BrandPreviewView:
        resolved = await resolved_tokens(self._deps.brand, user_id, profile_id)
        state = await self._deps.states.load(user_id, profile_id)
        if state is None:
            raise BrandPreviewNotFoundError
        return await self._view(profile_id, state, preview_id_for(user_id, profile_id, resolved.tokens))

    async def _view(self, profile_id: UUID, state: PreviewState, current_id: UUID) -> BrandPreviewView:
        ready = state.status == "ready"
        ttl = self._deps.url_ttl
        stills = [
            BrandPreviewStillView(
                scene=SCENE_NAMES[still.scene_id],
                aspect=still.aspect,
                url=await self._deps.storage.presigned_get_url(still.key, expires_in=ttl),
                width=still.width,
                height=still.height,
            )
            for still in (state.stills if ready else ())
        ]
        return BrandPreviewView(
            preview_id=state.preview_id,
            profile_id=profile_id,
            status=state.status,
            scenes=[SCENE_NAMES[scene_id] for scene_id in state.scene_ids],
            aspects=[aspect_of(aspect.value) for aspect in PREVIEW_ASPECTS],
            stills=stills,
            error_code=state.error_code,
            outdated=state.preview_id != current_id,
            requested_at=state.requested_at,
            finished_at=state.finished_at,
            expires_at=self._deps.clock.now() + ttl if stills else None,
        )


@dataclass(frozen=True, slots=True)
class RendererDeps:
    brand: BrandResolver
    states: PreviewStates
    storage: Storage
    clock: Clock
    capture: StillCapture
    max_wait: timedelta
    finished_ttl: timedelta = FINISHED_TTL


class BrandPreviewRenderer:
    def __init__(self, deps: RendererDeps) -> None:
        self._deps = deps

    async def render(self, user_id: UUID, profile_id: UUID, preview_id: UUID) -> PreviewState | None:
        states = self._deps.states
        try:
            state = await states.load(user_id, profile_id)
            if state is None or state.preview_id != preview_id or state.status != "pending":
                logger.info("brand.preview_superseded", preview_id=str(preview_id))
                return None
            return await self._run(user_id, profile_id, state)
        finally:
            await states.release(user_id, preview_id)

    async def _run(self, user_id: UUID, profile_id: UUID, state: PreviewState) -> PreviewState | None:
        deps = self._deps
        preview_id = state.preview_id
        if deps.clock.now() - state.requested_at > deps.max_wait:
            logger.info("brand.preview_expired", preview_id=str(preview_id))
            return await self._save(user_id, profile_id, state.failed(deps.clock.now(), EXPIRED_CODE))
        resolved = await surviving_brand(deps.brand, user_id, profile_id)
        if resolved is None:
            await deps.states.delete(user_id, profile_id)
            return None
        tokens = resolved.tokens
        if preview_id_for(user_id, profile_id, tokens) != preview_id:
            logger.info("brand.preview_superseded", preview_id=str(preview_id))
            return None
        try:
            stills = await self._stills(user_id, profile_id, preview_id, tokens, resolved.copy_rules.language)
        except StillCaptureError as error:
            logger.warning("brand.preview_failed", preview_id=str(preview_id), code=error.code)
            return await self._save(user_id, profile_id, state.failed(deps.clock.now(), error.code))
        except Exception:
            await self._save(user_id, profile_id, state.failed(deps.clock.now(), FAILED_CODE))
            raise
        if await surviving_brand(deps.brand, user_id, profile_id) is None:
            await self._discard(user_id, profile_id, preview_id)
            return None
        logger.info("brand.preview_ready", preview_id=str(preview_id), stills=len(stills))
        return await self._save(user_id, profile_id, state.finished(deps.clock.now(), stills))

    async def _discard(self, user_id: UUID, profile_id: UUID, preview_id: UUID) -> None:
        await self._deps.storage.delete_prefix(brand_preview_prefix(user_id, profile_id))
        await self._deps.states.delete(user_id, profile_id)
        logger.info("brand.preview_discarded", preview_id=str(preview_id))

    async def _save(self, user_id: UUID, profile_id: UUID, state: PreviewState) -> PreviewState:
        await self._deps.states.save(user_id, profile_id, state, self._deps.finished_ttl)
        return state

    async def _stills(
        self, user_id: UUID, profile_id: UUID, preview_id: UUID, tokens: BrandTokens, language: str
    ) -> list[StoredStill]:
        narration = preview_narration(tokens)
        request = StillRequest(
            owner_id=user_id,
            render_id=preview_id,
            html=preview_composition(tokens, language),
            narration=narration,
            aspects=PREVIEW_ASPECTS,
            samples=preview_samples(narration),
            seed=preview_seed(preview_id),
            brand=tokens,
        )
        stills: list[StoredStill] = []
        for frame in await self._deps.capture.capture(request):
            key = brand_preview_still_key(user_id, profile_id, preview_id, frame.scene_id, frame.aspect.value)
            width, height = png_size(frame.png)
            await self._deps.storage.put(key, single_chunk(frame.png), content_type=PNG_CONTENT_TYPE)
            stills.append(
                StoredStill(
                    scene_id=frame.scene_id, aspect=aspect_of(frame.aspect.value), key=key, width=width, height=height
                )
            )
        return stills
