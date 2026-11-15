import io
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from PIL import Image
from tests.unit.modules.brand.support import OTHER, USER, Harness, MemoryStates, build_harness, logo_png

from motionile.engine.render.media import BRAND_INTRO_SCENE_ID, BRAND_OUTRO_SCENE_ID
from motionile.engine.render.models import Aspect
from motionile.engine.render.sanitize import sanitize_composition
from motionile.modules.brand.exceptions import (
    BrandPreviewNotFoundError,
    BrandPreviewUnavailableError,
    BrandProfileNotFoundError,
)
from motionile.modules.brand.preview import (
    PREVIEW_ASPECTS,
    BrandPreviewRenderer,
    BrandPreviewService,
    PreviewDeps,
    RendererDeps,
    png_size,
    preview_composition,
    preview_id_for,
    preview_narration,
    preview_samples,
    preview_scene_ids,
)
from motionile.modules.brand.schemas import BrandProfileCreateRequest, BrandProfileUpdateRequest
from motionile.modules.media import CapturedFrame, StillCaptureError, StillRequest, brand_preview_prefix


def png(width: int, height: int) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (width, height), (20, 20, 24)).save(output, format="PNG")
    return output.getvalue()


@dataclass
class FakeCapture:
    error: StillCaptureError | None = None
    crash: bool = False
    requests: list[StillRequest] = field(default_factory=list[StillRequest])

    async def capture(self, request: StillRequest) -> list[CapturedFrame]:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        if self.crash:
            raise RuntimeError("the browser crashed")
        sizes = {Aspect.LANDSCAPE: (64, 36), Aspect.PORTRAIT: (36, 64), Aspect.SQUARE: (48, 48)}
        return [
            CapturedFrame(sample.scene_id, aspect, sample.time_ms, png(*sizes[aspect]))
            for aspect in request.aspects
            for sample in request.samples
        ]


@dataclass
class World:
    harness: Harness
    states: MemoryStates
    capture: FakeCapture
    queued: list[tuple[UUID, UUID, UUID]]
    previews: BrandPreviewService
    renderer: BrandPreviewRenderer


@pytest.fixture
def world() -> World:
    harness = build_harness()
    states = MemoryStates()
    capture = FakeCapture()
    queued: list[tuple[UUID, UUID, UUID]] = []

    async def enqueue(user_id: UUID, profile_id: UUID, preview_id: UUID) -> None:
        queued.append((user_id, profile_id, preview_id))

    previews = BrandPreviewService(
        PreviewDeps(
            brand=harness.service,
            states=states,
            storage=harness.storage,
            clock=harness.clock,
            url_ttl=timedelta(minutes=15),
            enqueue=enqueue,
        )
    )
    renderer = BrandPreviewRenderer(
        RendererDeps(
            brand=harness.service, states=states, storage=harness.storage, clock=harness.clock, capture=capture
        )
    )
    return World(harness, states, capture, queued, previews, renderer)


async def branded_profile(harness: Harness, **fields: Any) -> UUID:
    request = BrandProfileCreateRequest.model_validate(
        {"name": "Acme", "endCard": {"enabled": True, "ctaText": "Try Acme"}, **fields}
    )
    profile = await harness.service.create_profile(USER, request)
    await harness.service.upload_logo(USER, profile.id, logo_png())
    await harness.service.update_profile(
        USER, profile.id, BrandProfileUpdateRequest.model_validate({"intro": {"enabled": True}})
    )
    return profile.id


async def test_a_preview_is_queued_once_per_profile_version(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    first = await world.previews.request(USER, profile_id)
    again = await world.previews.request(USER, profile_id)
    assert first.status == "pending"
    assert first.scenes == ["intro", "endCard"]
    assert first.aspects == ["16:9", "9:16", "1:1"]
    assert again.preview_id == first.preview_id
    assert world.queued == [(USER, profile_id, first.preview_id)]
    assert not first.outdated


async def test_a_changed_profile_gets_a_new_preview_and_the_old_one_reads_outdated(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    first = await world.previews.request(USER, profile_id)
    await world.harness.service.update_profile(
        USER, profile_id, BrandProfileUpdateRequest.model_validate({"endCard": {"enabled": True, "ctaText": "Go"}})
    )
    stale = await world.previews.status(USER, profile_id)
    fresh = await world.previews.request(USER, profile_id)
    assert stale.outdated
    assert fresh.preview_id != first.preview_id
    assert len(world.queued) == 2


async def test_the_preview_is_owner_scoped(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    await world.previews.request(USER, profile_id)
    with pytest.raises(BrandProfileNotFoundError):
        await world.previews.request(OTHER, profile_id)
    with pytest.raises(BrandProfileNotFoundError):
        await world.previews.status(OTHER, profile_id)
    assert len(world.queued) == 1


async def test_a_profile_without_intro_or_end_card_cannot_be_previewed(world: World) -> None:
    profile = await world.harness.service.create_profile(
        USER, BrandProfileCreateRequest.model_validate({"name": "Plain"})
    )
    with pytest.raises(BrandPreviewUnavailableError):
        await world.previews.request(USER, profile.id)
    with pytest.raises(BrandPreviewNotFoundError):
        await world.previews.status(USER, profile.id)
    assert world.queued == []


async def test_rendering_stores_private_stills_and_returns_signed_urls(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    accepted = await world.previews.request(USER, profile_id)
    state = await world.renderer.render(USER, profile_id, accepted.preview_id)
    assert state is not None
    assert state.status == "ready"
    request = world.capture.requests[0]
    assert request.brand is not None
    assert request.aspects == PREVIEW_ASPECTS
    assert [sample.scene_id for sample in request.samples] == [BRAND_INTRO_SCENE_ID, BRAND_OUTRO_SCENE_ID]
    keys = [still.key for still in state.stills]
    assert len(keys) == 6
    prefix = brand_preview_prefix(USER, profile_id)
    assert all(key.startswith(prefix) and key.startswith("work/") for key in keys)
    assert all(key in world.harness.storage.objects for key in keys)
    view = await world.previews.status(USER, profile_id)
    assert view.status == "ready"
    assert {(still.scene, still.aspect) for still in view.stills} == {
        (scene, aspect) for scene in ("intro", "endCard") for aspect in ("16:9", "9:16", "1:1")
    }
    assert all(still.url != still_key for still in view.stills for still_key in keys)
    assert view.expires_at is not None
    portrait = next(still for still in view.stills if still.aspect == "9:16")
    assert (portrait.width, portrait.height) == (36, 64)


async def test_a_capture_failure_marks_the_preview_failed_and_a_new_request_retries(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    accepted = await world.previews.request(USER, profile_id)
    world.capture.error = StillCaptureError("network_violation", "blocked")
    state = await world.renderer.render(USER, profile_id, accepted.preview_id)
    assert state is not None
    assert (state.status, state.error_code) == ("failed", "network_violation")
    failed = await world.previews.status(USER, profile_id)
    assert failed.stills == []
    retried = await world.previews.request(USER, profile_id)
    assert retried.status == "pending"
    assert len(world.queued) == 2


async def test_an_unexpected_failure_is_recorded_and_raised(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    accepted = await world.previews.request(USER, profile_id)
    world.capture.crash = True
    with pytest.raises(RuntimeError):
        await world.renderer.render(USER, profile_id, accepted.preview_id)
    state = world.states.states[(USER, profile_id)]
    assert (state.status, state.error_code) == ("failed", "brand_preview_failed")


async def test_a_superseded_or_deleted_preview_is_not_rendered(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    accepted = await world.previews.request(USER, profile_id)
    assert await world.renderer.render(USER, profile_id, UUID(int=1)) is None
    await world.harness.service.delete_profile(USER, profile_id)
    assert await world.renderer.render(USER, profile_id, accepted.preview_id) is None
    assert world.capture.requests == []
    assert (USER, profile_id) not in world.states.states


async def test_deleting_a_profile_removes_its_stills(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    accepted = await world.previews.request(USER, profile_id)
    await world.renderer.render(USER, profile_id, accepted.preview_id)
    await world.harness.service.delete_profile(USER, profile_id)
    prefix = brand_preview_prefix(USER, profile_id)
    assert not [key for key in world.harness.storage.objects if key.startswith(prefix)]


async def test_the_composition_holds_only_the_brand_scenes_and_passes_the_sanitizer(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    resolved = await world.harness.service.resolve_for_job(USER, profile_id)
    assert resolved is not None
    tokens = resolved.tokens
    narration = preview_narration(tokens)
    html = preview_composition(tokens, "en")
    result = sanitize_composition(html, scene_ids=[scene.id for scene in narration.scenes])
    assert not result.errors
    assert "/v1.1/" in html
    assert preview_scene_ids(tokens) == (BRAND_INTRO_SCENE_ID, BRAND_OUTRO_SCENE_ID)
    assert narration.total_duration_ms == tokens.intro.duration_ms + tokens.end_card.duration_ms
    samples = preview_samples(narration)
    assert all(
        scene.start_ms < sample.time_ms < scene.end_ms for scene, sample in zip(narration.scenes, samples, strict=True)
    )
    assert preview_id_for(USER, profile_id, tokens) == preview_id_for(USER, profile_id, tokens)
    assert preview_id_for(OTHER, profile_id, tokens) != preview_id_for(USER, profile_id, tokens)


def test_png_size_reads_the_header_and_refuses_other_bytes() -> None:
    assert png_size(png(7, 3)) == (7, 3)
    with pytest.raises(ValueError, match="PNG"):
        png_size(b"GIF89a")
