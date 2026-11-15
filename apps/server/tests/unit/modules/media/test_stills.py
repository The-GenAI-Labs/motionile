from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID

import pytest
from tests.unit.modules.media.test_composition_check import FakeBrowser, Opener, golden_html, golden_narration

from motionile.engine.brand import BrandPalette, BrandTokens, CaptionStyle, EndCard
from motionile.engine.render.media import RenderMedia
from motionile.engine.render.models import Aspect, NetworkViolationError, ValidationIssue
from motionile.modules.media import FrameSample, StillCaptureError, StillCaptureService, StillRequest
from motionile.modules.media.keys import brand_preview_prefix, brand_preview_still_key, user_brand_preview_prefix
from motionile.modules.media.pipeline.media_staging import MediaStagingError
from motionile.modules.media.stills import still_choices

OWNER = UUID("0199eb00-0000-7000-8000-0000000000f1")
PROFILE = UUID("0199eb00-0000-7000-8000-0000000000f2")
PREVIEW = UUID("0199eb00-0000-7000-8000-0000000000f3")


def brand() -> BrandTokens:
    return BrandTokens(
        palette=BrandPalette(
            background="#101010",
            surface="#202020",
            text="#fafafa",
            muted_text="#a0a0a0",
            accent="#33aaff",
            secondary="#ffaa33",
        ),
        heading_family="Poppins",
        body_family="Inter",
        end_card=EndCard(enabled=True, cta_text="Subscribe"),
        caption_style=CaptionStyle(font="inter", text_color="#ffffff", background_color="#000000"),
    )


def still_request(*, html: str | None = None, branded: bool = False) -> StillRequest:
    narration = golden_narration()
    return StillRequest(
        owner_id=OWNER,
        render_id=PREVIEW,
        html=html if html is not None else golden_html(),
        narration=narration,
        aspects=(Aspect.LANDSCAPE, Aspect.PORTRAIT, Aspect.SQUARE),
        samples=tuple(FrameSample(scene.id, scene.start_ms + 10) for scene in narration.scenes),
        seed=7,
        brand=brand() if branded else None,
    )


class Staging:
    def __init__(self, failure: MediaStagingError | None = None) -> None:
        self.failure = failure
        self.staged: list[StillRequest] = []

    @asynccontextmanager
    async def __call__(self, request: StillRequest) -> AsyncGenerator[RenderMedia | None]:
        self.staged.append(request)
        if self.failure is not None:
            raise self.failure
        yield None


async def test_every_aspect_is_captured_from_the_sanitized_document() -> None:
    browser = FakeBrowser()
    opener = Opener(browser)
    staging = Staging()
    service = StillCaptureService(opener, staging, timeout_seconds=30.0)
    frames = await service.capture(still_request())
    scenes = len(golden_narration().scenes)
    assert len(frames) == 3 * scenes
    assert [aspect for aspect, _ in browser.captured] == [Aspect.LANDSCAPE, Aspect.PORTRAIT, Aspect.SQUARE]
    assert {seed for _, seed in browser.captured} == {7}
    assert (opener.opened, opener.closed) == (1, 1)
    assert staging.staged[0].render_id == PREVIEW
    assert len(browser.validated) == 1
    assert browser.validated[0][1] == 7


def issue(code: str, severity: str) -> ValidationIssue:
    return ValidationIssue.model_validate(
        {"code": code, "severity": severity, "kind": "layout", "message": f"{code} in the end card"}
    )


async def test_a_composition_that_fails_the_browser_validator_is_never_captured() -> None:
    browser = FakeBrowser(issues=[issue("text_overflow", "error"), issue("low_contrast", "error")])
    opener = Opener(browser)
    service = StillCaptureService(opener, Staging(), timeout_seconds=30.0)
    with pytest.raises(StillCaptureError) as raised:
        await service.capture(still_request())
    assert raised.value.code == "validation_failed"
    assert raised.value.message == "The composition failed validation: low_contrast, text_overflow"
    assert len(browser.validated) == 1
    assert browser.captured == []
    assert (opener.opened, opener.closed) == (1, 1)


async def test_validator_warnings_do_not_block_the_stills() -> None:
    browser = FakeBrowser(issues=[issue("motion_static", "warning")])
    service = StillCaptureService(Opener(browser), Staging(), timeout_seconds=30.0)
    frames = await service.capture(still_request())
    assert len(frames) == 3 * len(golden_narration().scenes)


async def test_a_document_that_fails_the_sanitizer_never_reaches_the_browser() -> None:
    browser = FakeBrowser()
    opener = Opener(browser)
    service = StillCaptureService(opener, Staging(), timeout_seconds=30.0)
    hostile = golden_html().replace("</body>", '<img src="https://evil.example/x.png"></body>')
    with pytest.raises(StillCaptureError) as raised:
        await service.capture(still_request(html=hostile))
    assert raised.value.code == "invalid_composition"
    assert opener.opened == 0


async def test_sandbox_and_staging_failures_become_capture_errors_with_their_codes() -> None:
    sandboxed = StillCaptureService(
        Opener(FakeBrowser(failure=NetworkViolationError("blocked"))), Staging(), timeout_seconds=30.0
    )
    with pytest.raises(StillCaptureError) as network:
        await sandboxed.capture(still_request())
    assert network.value.code == "network_violation"
    staged = StillCaptureService(
        Opener(FakeBrowser()), Staging(MediaStagingError("logo missing")), timeout_seconds=30.0
    )
    with pytest.raises(StillCaptureError) as missing:
        await staged.capture(still_request())
    assert missing.value.code == "unsupported_composition"


def test_branded_stills_stage_the_brand_on_runtime_one_one() -> None:
    choices = still_choices(still_request(branded=True))
    assert choices.runtime_version == "1.1"
    assert choices.brand is not None
    assert [aspect.value for aspect in choices.aspects] == ["16:9", "9:16", "1:1"]
    assert still_choices(still_request()).brand is None


def test_preview_keys_are_private_work_keys_under_the_owner_and_profile() -> None:
    key = brand_preview_still_key(OWNER, PROFILE, PREVIEW, "brand-intro", "9:16")
    assert key == f"work/brand-previews/u/{OWNER}/{PROFILE}/{PREVIEW}/brand-intro-9x16.png"
    assert key.startswith(brand_preview_prefix(OWNER, PROFILE))
    assert brand_preview_prefix(OWNER, PROFILE).startswith(user_brand_preview_prefix(OWNER))
    with pytest.raises(ValueError, match="segment"):
        brand_preview_still_key(OWNER, PROFILE, PREVIEW, "../x", "16:9")
