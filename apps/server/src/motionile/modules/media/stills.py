import asyncio
import tempfile
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final
from uuid import UUID

import structlog

from motionile.core.resources import Resources
from motionile.core.storage.base import Storage
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.brand import BrandTokens
from motionile.engine.render.media import RenderMedia
from motionile.engine.render.models import Aspect, SandboxError
from motionile.engine.render.sanitize import sanitize_composition
from motionile.modules.media.assets import AssetService
from motionile.modules.media.builders import assets_for
from motionile.modules.media.composition_check import (
    RUNTIME_ONE_ONE,
    BrowserOpenerFactory,
    CapturedFrame,
    FrameSample,
)
from motionile.modules.media.domain import Aspect as RenderAspect
from motionile.modules.media.pipeline.media_staging import MediaStager, MediaStagingError
from motionile.modules.media.pipeline.workspace import Workspace
from motionile.modules.media.ports import Transaction
from motionile.modules.media.render_options import RenderBrand, RenderChoices

INVALID_COMPOSITION_CODE: Final = "invalid_composition"
UNSUPPORTED_COMPOSITION_CODE: Final = "unsupported_composition"
TIMEOUT_CODE: Final = "timeout"
VALIDATION_FAILED_CODE: Final = "validation_failed"

logger = structlog.get_logger(__name__)


class StillCaptureError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class StillRequest:
    owner_id: UUID
    render_id: UUID
    html: str
    narration: NarrationDocument
    aspects: tuple[Aspect, ...]
    samples: tuple[FrameSample, ...]
    seed: int
    brand: BrandTokens | None = None

    @property
    def scene_ids(self) -> list[str]:
        return [scene.id for scene in self.narration.scenes]


type StillStaging = Callable[[StillRequest], AbstractAsyncContextManager[RenderMedia | None]]


def still_choices(request: StillRequest) -> RenderChoices:
    return RenderChoices(
        aspects=[RenderAspect(aspect.value) for aspect in request.aspects],
        runtime_version=RUNTIME_ONE_ONE,
        brand=RenderBrand(tokens=request.brand) if request.brand is not None else None,
    )


def still_staging_for(transaction: Transaction, assets: AssetService, storage: Storage, parent: Path) -> StillStaging:
    @asynccontextmanager
    async def stage(request: StillRequest) -> AsyncGenerator[RenderMedia | None]:
        if request.brand is None:
            yield None
            return
        async with Workspace.open(storage, request.render_id, parent) as workspace:
            stager = MediaStager(transaction, assets, workspace, request.owner_id)
            yield await stager.stage(request.render_id, still_choices(request))

    return stage


class StillCaptureService:
    def __init__(self, open_browser: BrowserOpenerFactory, stage: StillStaging, *, timeout_seconds: float) -> None:
        self._open_browser = open_browser
        self._stage = stage
        self._timeout_seconds = timeout_seconds

    async def capture(self, request: StillRequest) -> list[CapturedFrame]:
        sanitized = await asyncio.to_thread(sanitize_composition, request.html, scene_ids=request.scene_ids)
        if sanitized.errors:
            codes = sorted({finding.code for finding in sanitized.errors})
            raise StillCaptureError(INVALID_COMPOSITION_CODE, f"The composition failed sanitizing: {', '.join(codes)}")
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await self._captured(request, sanitized.html)
        except MediaStagingError as error:
            raise StillCaptureError(UNSUPPORTED_COMPOSITION_CODE, error.message) from None
        except SandboxError as error:
            raise StillCaptureError(error.code, error.message) from None
        except TimeoutError:
            raise StillCaptureError(TIMEOUT_CODE, "The stills did not finish in time") from None

    async def _captured(self, request: StillRequest, html: str) -> list[CapturedFrame]:
        frames: list[CapturedFrame] = []
        samples: Sequence[FrameSample] = request.samples
        async with self._stage(request) as media, self._open_browser() as browser:
            report = await browser.validate(html, request.narration, request.aspects, request.seed, media)
            if report.errors:
                codes = ", ".join(sorted({issue.code for issue in report.errors}))
                raise StillCaptureError(VALIDATION_FAILED_CODE, f"The composition failed validation: {codes}")
            for aspect in request.aspects:
                frames.extend(await browser.capture(html, request.narration, aspect, request.seed, samples, media))
        logger.info("media.stills_captured", stills=len(frames), aspects=len(request.aspects))
        return frames


def still_capture_for(resources: Resources) -> StillCaptureService:
    from motionile.modules.media.check_browser import check_browser_opener  # noqa: PLC0415

    settings = resources.settings
    return StillCaptureService(
        check_browser_opener(settings),
        still_staging_for(
            resources.database.transaction,
            assets_for(resources),
            resources.storage,
            settings.render.work_directory or Path(tempfile.gettempdir()),
        ),
        timeout_seconds=float(settings.render.stage_timeout_seconds),
    )
