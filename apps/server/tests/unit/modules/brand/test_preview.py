import io
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from PIL import Image
from tests.fakes.settings import make_settings
from tests.unit.modules.brand.support import OTHER, USER, Harness, MemoryStates, build_harness, logo_png

from motionile.engine.render.media import BRAND_INTRO_SCENE_ID, BRAND_OUTRO_SCENE_ID
from motionile.engine.render.models import Aspect
from motionile.engine.render.sanitize import sanitize_composition
from motionile.modules.brand.exceptions import (
    BrandPreviewNotFoundError,
    BrandPreviewPendingError,
    BrandPreviewUnavailableError,
    BrandProfileNotFoundError,
)
from motionile.modules.brand.factory import preview_max_wait, preview_pending_ttl
from motionile.modules.brand.preview import (
    EXPIRED_CODE,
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
from motionile.modules.brand.preview_state import PendingPreview
from motionile.modules.brand.schemas import BrandProfileCreateRequest, BrandProfileUpdateRequest
from motionile.modules.media import CapturedFrame, StillCaptureError, StillRequest, brand_preview_prefix

PENDING_TTL = timedelta(hours=2)
MAX_WAIT = timedelta(hours=1)


def png(width: int, height: int) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (width, height), (20, 20, 24)).save(output, format="PNG")
    return output.getvalue()


type CaptureHook = Callable[[], Awaitable[None]]


@dataclass
class FakeCapture:
    error: StillCaptureError | None = None
    crash: bool = False
    during: CaptureHook | None = None
    requests: list[StillRequest] = field(default_factory=list[StillRequest])

    async def capture(self, request: StillRequest) -> list[CapturedFrame]:
        self.requests.append(request)
        if self.during is not None:
            await self.during()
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
class Queue:
    queued: list[tuple[UUID, UUID, UUID]] = field(default_factory=list[tuple[UUID, UUID, UUID]])
    failure: Exception | None = None

    async def enqueue(self, user_id: UUID, profile_id: UUID, preview_id: UUID) -> None:
        if self.failure is not None:
            raise self.failure
        self.queued.append((user_id, profile_id, preview_id))


@dataclass
class World:
    harness: Harness
    states: MemoryStates
    capture: FakeCapture
    queue: Queue
    previews: BrandPreviewService
    renderer: BrandPreviewRenderer

    @property
    def queued(self) -> list[tuple[UUID, UUID, UUID]]:
        return self.queue.queued


@pytest.fixture
def world() -> World:
    harness = build_harness()
    states = harness.states
    capture = FakeCapture()
    queue = Queue()
    previews = BrandPreviewService(
        PreviewDeps(
            brand=harness.service,
            states=states,
            storage=harness.storage,
            clock=harness.clock,
            url_ttl=timedelta(minutes=15),
            enqueue=queue.enqueue,
            pending_ttl=PENDING_TTL,
        )
    )
    renderer = BrandPreviewRenderer(
        RendererDeps(
            brand=harness.service,
            states=states,
            storage=harness.storage,
            clock=harness.clock,
            capture=capture,
            max_wait=MAX_WAIT,
        )
    )
    return World(harness, states, capture, queue, previews, renderer)


async def branded_profile(harness: Harness, *, user_id: UUID = USER, **fields: Any) -> UUID:
    request = BrandProfileCreateRequest.model_validate(
        {"name": "Acme", "endCard": {"enabled": True, "ctaText": "Try Acme"}, **fields}
    )
    profile = await harness.service.create_profile(user_id, request)
    await harness.service.upload_logo(user_id, profile.id, logo_png())
    await harness.service.update_profile(
        user_id, profile.id, BrandProfileUpdateRequest.model_validate({"intro": {"enabled": True}})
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


async def test_a_changed_profile_waits_for_the_pending_version_then_gets_a_new_preview(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    first = await world.previews.request(USER, profile_id)
    await world.harness.service.update_profile(
        USER, profile_id, BrandProfileUpdateRequest.model_validate({"endCard": {"enabled": True, "ctaText": "Go"}})
    )
    stale = await world.previews.status(USER, profile_id)
    with pytest.raises(BrandPreviewPendingError):
        await world.previews.request(USER, profile_id)
    assert await world.renderer.render(USER, profile_id, first.preview_id) is None
    fresh = await world.previews.request(USER, profile_id)
    assert stale.outdated
    assert fresh.preview_id != first.preview_id
    assert len(world.queued) == 2
    assert world.capture.requests == []


async def test_only_one_preview_per_user_is_pending_across_profiles(world: World) -> None:
    first_id = await branded_profile(world.harness)
    second_id = await branded_profile(world.harness, name="Second")
    foreign_id = await branded_profile(world.harness, user_id=OTHER)
    first = await world.previews.request(USER, first_id)
    with pytest.raises(BrandPreviewPendingError) as refused:
        await world.previews.request(USER, second_id)
    assert refused.value.code == "brand_preview_pending"
    assert refused.value.status_code == 409
    assert (await world.previews.request(USER, first_id)).preview_id == first.preview_id
    assert (await world.previews.request(OTHER, foreign_id)).status == "pending"
    assert (USER, second_id) not in world.states.states
    await world.renderer.render(USER, first_id, first.preview_id)
    assert USER not in world.states.pending
    second = await world.previews.request(USER, second_id)
    assert second.status == "pending"
    assert [entry[1] for entry in world.queued] == [first_id, foreign_id, second_id]


async def test_a_failed_enqueue_leaves_no_pending_state_or_claim(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    world.queue.failure = ConnectionError("the queue is down")
    with pytest.raises(ConnectionError):
        await world.previews.request(USER, profile_id)
    assert world.states.states == {}
    assert world.states.pending == {}
    world.queue.failure = None
    retried = await world.previews.request(USER, profile_id)
    assert retried.status == "pending"
    assert len(world.queued) == 1


async def test_the_pending_state_and_claim_live_for_the_configured_ttl(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    await world.previews.request(USER, profile_id)
    assert world.states.ttls == [PENDING_TTL]
    assert world.states.claim_ttls == [PENDING_TTL]


def test_the_pending_ttl_outlasts_the_longest_queue_wait_and_the_capture() -> None:
    render = make_settings().render
    wait = timedelta(seconds=render.preview_max_wait_seconds)
    capture = timedelta(seconds=render.stage_timeout_seconds)
    assert preview_max_wait(render) == wait
    assert preview_pending_ttl(render) == wait + capture
    assert preview_pending_ttl(render) > preview_max_wait(render)
    tuned = render.model_copy(update={"preview_max_wait_seconds": 7_200})
    assert preview_pending_ttl(tuned) == timedelta(seconds=7_200) + capture


async def test_a_preview_that_waited_past_the_limit_fails_without_rendering(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    accepted = await world.previews.request(USER, profile_id)
    world.harness.clock.advance(MAX_WAIT + timedelta(seconds=1))
    state = await world.renderer.render(USER, profile_id, accepted.preview_id)
    assert state is not None
    assert (state.status, state.error_code) == ("failed", EXPIRED_CODE)
    assert world.capture.requests == []
    assert world.states.pending == {}
    assert (await world.previews.request(USER, profile_id)).status == "pending"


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
    assert world.states.pending == {USER: PendingPreview(profile_id=profile_id, preview_id=accepted.preview_id)}
    state = await world.renderer.render(USER, profile_id, accepted.preview_id)
    assert state is not None
    assert state.status == "ready"
    assert world.states.pending == {}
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
    assert world.states.pending == {}


async def test_a_superseded_or_deleted_preview_is_not_rendered(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    accepted = await world.previews.request(USER, profile_id)
    assert await world.renderer.render(USER, profile_id, UUID(int=1)) is None
    assert USER in world.states.pending
    await world.harness.service.delete_profile(USER, profile_id)
    assert await world.renderer.render(USER, profile_id, accepted.preview_id) is None
    assert world.capture.requests == []
    assert (USER, profile_id) not in world.states.states


async def test_stills_uploaded_after_the_profile_was_deleted_are_removed(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    accepted = await world.previews.request(USER, profile_id)

    async def delete_meanwhile() -> None:
        await world.harness.service.delete_profile(USER, profile_id)

    world.capture.during = delete_meanwhile
    assert await world.renderer.render(USER, profile_id, accepted.preview_id) is None
    assert len(world.capture.requests) == 1
    prefix = brand_preview_prefix(USER, profile_id)
    assert not [key for key in world.harness.storage.objects if key.startswith(prefix)]
    assert world.states.states == {}
    assert world.states.pending == {}


async def test_deleting_a_profile_removes_its_stills_and_its_preview_state(world: World) -> None:
    profile_id = await branded_profile(world.harness)
    accepted = await world.previews.request(USER, profile_id)
    await world.renderer.render(USER, profile_id, accepted.preview_id)
    assert (USER, profile_id) in world.states.states
    await world.harness.service.delete_profile(USER, profile_id)
    prefix = brand_preview_prefix(USER, profile_id)
    assert not [key for key in world.harness.storage.objects if key.startswith(prefix)]
    assert world.states.states == {}


async def test_deleting_a_profile_with_a_pending_preview_frees_the_users_slot(world: World) -> None:
    pending_id = await branded_profile(world.harness)
    other_id = await branded_profile(world.harness, name="Second")
    await world.previews.request(USER, pending_id)
    await world.harness.service.delete_profile(USER, pending_id)
    assert world.states.pending == {}
    assert (await world.previews.request(USER, other_id)).status == "pending"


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
