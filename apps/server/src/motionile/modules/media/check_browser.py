import asyncio
import io
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from typing import Final

from PIL import Image, ImageOps

from motionile.core.config import Settings
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.render.media import RenderMedia
from motionile.engine.render.models import Aspect, PageError, ValidationReport
from motionile.engine.render.runtime import RuntimeVersion
from motionile.engine.render.sandbox import PageSpec, RenderSandbox, RuntimeAssetPayload
from motionile.engine.render.validate import validate_composition
from motionile.modules.media.composition_check import (
    MAX_FRAME_WIDTH,
    BrowserOpenerFactory,
    CapturedFrame,
    CheckBrowser,
    FrameSample,
)
from motionile.modules.media.pipeline.toolchain import engine_config, engine_runtime_assets
from motionile.modules.media.runtime_asset_source import (
    NoRuntimeAssets,
    RuntimeAssetSource,
    RuntimeAssetStagingError,
    stage_runtime_assets,
)

PNG_FORMAT: Final = "PNG"


def downscale_png(png: bytes, max_width: int = MAX_FRAME_WIDTH) -> bytes:
    with Image.open(io.BytesIO(png)) as opened:
        if opened.width <= max_width:
            return png
        height = max(1, round(opened.height * max_width / opened.width))
        resized = ImageOps.fit(opened.convert("RGB"), (max_width, height), method=Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    resized.save(buffer, format=PNG_FORMAT, optimize=True)
    return buffer.getvalue()


def composition_runtime(html: str) -> RuntimeVersion:
    return RuntimeVersion.V1_2 if RuntimeVersion.V1_2.base_url in html else RuntimeVersion.V1


class EngineCheckBrowser:
    def __init__(
        self,
        sandbox: RenderSandbox,
        runtime_assets: RuntimeAssetSource,
        *,
        max_runtime_asset_bytes: int,
    ) -> None:
        self._sandbox = sandbox
        self._runtime_assets = runtime_assets
        self._max_runtime_asset_bytes = max_runtime_asset_bytes

    async def _staged_runtime_assets(self, html: str) -> Mapping[str, RuntimeAssetPayload]:
        try:
            staged = await stage_runtime_assets(
                self._runtime_assets,
                html,
                composition_runtime(html),
                max_total_bytes=self._max_runtime_asset_bytes,
            )
        except RuntimeAssetStagingError as error:
            raise PageError([f"{error.code.value}: {error.message}"]) from error
        return engine_runtime_assets(staged)

    async def validate(
        self,
        html: str,
        narration: NarrationDocument,
        aspects: Sequence[Aspect],
        seed: int,
        media: RenderMedia | None = None,
    ) -> ValidationReport:
        return await validate_composition(
            self._sandbox,
            html,
            narration,
            aspects,
            seed=seed,
            media=media,
            runtime_assets=await self._staged_runtime_assets(html),
        )

    async def capture(  # noqa: PLR0913, PLR0917
        self,
        html: str,
        narration: NarrationDocument,
        aspect: Aspect,
        seed: int,
        samples: Sequence[FrameSample],
        media: RenderMedia | None = None,
    ) -> list[CapturedFrame]:
        frames: list[CapturedFrame] = []
        spec = PageSpec(
            html=html,
            narration=narration,
            aspect=aspect,
            seed=seed,
            media=media,
            runtime_assets=await self._staged_runtime_assets(html),
        )
        async with self._sandbox.page(spec) as page:
            for sample in samples:
                png = await page.capture_at(sample.time_ms)
                scaled = await asyncio.to_thread(downscale_png, png)
                frames.append(CapturedFrame(sample.scene_id, aspect, sample.time_ms, scaled))
        return frames


def check_browser_opener(settings: Settings, runtime_assets: RuntimeAssetSource | None = None) -> BrowserOpenerFactory:
    @asynccontextmanager
    async def open_browser() -> AsyncGenerator[CheckBrowser]:
        config = engine_config(settings, settings.render.fps)
        async with RenderSandbox(config) as sandbox:
            yield EngineCheckBrowser(
                sandbox,
                runtime_assets or NoRuntimeAssets(),
                max_runtime_asset_bytes=settings.render.max_runtime_asset_bytes,
            )

    return open_browser
