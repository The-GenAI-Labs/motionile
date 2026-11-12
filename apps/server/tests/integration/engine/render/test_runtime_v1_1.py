import io
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import pytest
from PIL import Image
from tests.integration.engine.render.support import FIXTURES, render_config

from motionile.engine.audio.models import WordTiming
from motionile.engine.audio.narration import SceneAudio, assemble_narration, silent_scene
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.brand import BrandPalette, BrandTokens, CaptionStyle, EndCard, IntroSpec, LogoRef, Watermark
from motionile.engine.ffmpeg import FfmpegTools
from motionile.engine.render.capture import CaptureRequest, ChunkPlan, HashFrameSink, capture_aspect
from motionile.engine.render.media import RenderMedia, StagedFile, StagedImage, StagedSequence
from motionile.engine.render.models import Aspect, NetworkViolationError
from motionile.engine.render.sandbox import PageSpec, RenderSandbox
from motionile.engine.render.sanitize import sanitize_composition
from motionile.engine.render.synthetic import SCENE_LEAD_OUT_MS, word_duration_ms
from motionile.engine.render.validate import validate_composition

pytestmark = [pytest.mark.slow, pytest.mark.asyncio(loop_scope="module")]

GOLDEN = FIXTURES / "compositions" / "v1_1" / "branded-media"
RENDER_ID = UUID("0199eb00-0000-7000-8000-0000000000b0")
IMAGE_ID = UUID("0199eb00-0000-7000-8000-0000000000b1")
SEQUENCE_ID = UUID("0199eb00-0000-7000-8000-0000000000b2")
LOGO_ID = UUID("0199eb00-0000-7000-8000-0000000000b3")
PADDING_MS = 400
SEED = 20261106
FRAMES = 12
SEQUENCE_FPS = 15


def golden_narration() -> NarrationDocument:
    document = cast("dict[str, Any]", json.loads((GOLDEN / "narration.json").read_text(encoding="utf-8")))
    scenes: list[SceneAudio] = [silent_scene("brand-intro", int(document["brand"]["introMs"]))]
    for scene in cast("list[dict[str, str]]", document["scenes"]):
        words: list[WordTiming] = []
        cursor = 0
        for text in scene["text"].split():
            words.append(WordTiming(text, cursor, cursor + word_duration_ms(text)))
            cursor += word_duration_ms(text)
        scenes.append(SceneAudio(scene["sceneId"], scene["text"], cursor + SCENE_LEAD_OUT_MS, tuple(words)))
    scenes.append(silent_scene("brand-outro", int(document["brand"]["outroMs"])))
    return assemble_narration(scenes, PADDING_MS)


def webp(color: tuple[int, int, int], size: tuple[int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="WEBP", quality=80)
    return buffer.getvalue()


def png(color: tuple[int, int, int, int], size: tuple[int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def brand_tokens() -> BrandTokens:
    return BrandTokens(
        palette=BrandPalette(
            background="#0B1420",
            surface="#14233A",
            text="#F5F7FA",
            muted_text="#AAB4C3",
            accent="#4FB3FF",
            secondary="#FFC857",
        ),
        heading_family="Poppins",
        body_family="Inter",
        logo=LogoRef(asset_id=LOGO_ID, width=400, height=200),
        watermark=Watermark(enabled=True, position="top-right"),
        intro=IntroSpec(enabled=True, duration_ms=1500, motion="scale"),
        end_card=EndCard(enabled=True, cta_text="Follow for calm explainers", handle="@motionile", duration_ms=2500),
        caption_style=CaptionStyle(font="inter", text_color="#FFFFFF", background_color="#000000"),
    )


def staged_media(directory: Path, *, render_id: UUID = RENDER_ID) -> RenderMedia:
    directory.mkdir(parents=True, exist_ok=True)
    variants: dict[str, StagedFile] = {}
    for label, size in (("16x9", (1920, 1080)), ("9x16", (1080, 1920)), ("1x1", (1080, 1080))):
        path = directory / f"lake-{label}.webp"
        path.write_bytes(webp((40, 70, 110), size))
        variants[label] = StagedFile(path, "image/webp")
    frames = directory / "waves.webps"
    frames.write_bytes(b"".join(webp((index * 20, 90, 160), (640, 360)) for index in range(FRAMES)))
    logo = directory / "logo.png"
    logo.write_bytes(png((255, 200, 87, 255), (400, 200)))
    return RenderMedia(
        render_id=render_id,
        brand=brand_tokens(),
        credits=("Photo by Test Author on Pexels",),
        images={
            IMAGE_ID: StagedImage(IMAGE_ID, "background", "A calm lake", 1920, 1080, variants),
            LOGO_ID: StagedImage(LOGO_ID, "logo", "", 400, 200, {"original": StagedFile(logo, "image/png")}),
        },
        sequences={
            SEQUENCE_ID: StagedSequence(
                SEQUENCE_ID,
                "b-roll",
                "Waves",
                640,
                360,
                SEQUENCE_FPS,
                FRAMES,
                FRAMES * 1000 // SEQUENCE_FPS,
                StagedFile(frames, "image/webp"),
            )
        },
    )


def recording_sinks(sinks: dict[int, HashFrameSink]) -> Callable[[Aspect, ChunkPlan], Awaitable[HashFrameSink]]:
    async def sink_for(aspect: Aspect, chunk: ChunkPlan) -> HashFrameSink:
        del aspect
        sinks[chunk.index] = HashFrameSink()
        return sinks[chunk.index]

    return sink_for


def golden_html() -> str:
    return (GOLDEN / "composition.html").read_text(encoding="utf-8")


async def test_the_golden_is_clean_and_valid_in_every_aspect(sandbox: RenderSandbox, tmp_path: Path) -> None:
    narration = golden_narration()
    sanitized = sanitize_composition(golden_html(), scene_ids=[scene.id for scene in narration.scenes])

    report = await validate_composition(
        sandbox, sanitized.html, narration, list(Aspect), seed=SEED, media=staged_media(tmp_path)
    )

    assert sanitized.findings == ()
    assert sanitized.runtime_version == "v1.1"
    assert report.errors == ()
    assert report.stats.aspects == 3


async def test_brand_tokens_fonts_watermark_and_media_reach_the_page(sandbox: RenderSandbox, tmp_path: Path) -> None:
    spec = PageSpec(golden_html(), golden_narration(), Aspect.LANDSCAPE, SEED, media=staged_media(tmp_path))

    async with sandbox.page(spec) as page:
        state = await page.evaluate(
            """() => ({
              bg: getComputedStyle(document.documentElement).getPropertyValue("--mo-bg").trim(),
              heading: getComputedStyle(document.querySelector(".mo-title")).fontFamily,
              loaded: Array.from(document.fonts).filter((face) => face.status === "loaded").map((face) => face.family),
              watermark: document.querySelectorAll("img[data-mo-watermark]").length,
              media: Array.from(document.querySelectorAll("img[data-mo-asset]")).map((image) => image.naturalWidth),
              runtime: window.__composition.runtime,
              unknown: window.__composition.media.unknown.length,
            })"""
        )

    assert state["bg"] == "#0B1420"
    assert state["heading"].split(",")[0].strip('" ') == "Poppins"
    assert {"Poppins", "Inter"} <= set(state["loaded"])
    assert state["watermark"] == 1
    assert state["media"] == [1920, 640]
    assert state["runtime"] == "1.1"
    assert state["unknown"] == 0


async def test_capture_with_sequences_is_frame_identical_across_runs(
    sandbox: RenderSandbox, tools: FfmpegTools, tmp_path: Path
) -> None:
    config = render_config(tools, tmp_path, fps=15, chunk_seconds=2, parallel_pages=2)
    media = staged_media(tmp_path / "media")
    request = CaptureRequest(golden_html(), golden_narration(), Aspect.SQUARE, SEED, media)
    runs: list[list[str]] = []
    for _ in range(2):
        sinks: dict[int, HashFrameSink] = {}
        await capture_aspect(sandbox, request, config, recording_sinks(sinks))
        runs.append([digest for index in sorted(sinks) for digest in sinks[index].hashes])

    assert runs[0] == runs[1]
    assert len(set(runs[0])) > 1


async def test_another_renders_assets_are_never_served(sandbox: RenderSandbox, tmp_path: Path) -> None:
    other = UUID("0199eb00-0000-7000-8000-0000000000ff")
    spec = PageSpec(
        golden_html(), golden_narration(), Aspect.LANDSCAPE, SEED, media=staged_media(tmp_path, render_id=other)
    )
    probe = f"https://runtime.motionile.local/assets/{RENDER_ID}/{IMAGE_ID}/16x9"

    with pytest.raises(NetworkViolationError) as raised:
        async with sandbox.page(spec) as page:
            await page.evaluate(
                "(url) => new Promise((resolve) => { const image = new Image(); image.onload = image.onerror = "
                "() => resolve(true); image.src = url; })",
                probe,
            )

    assert any("is not staged" in violation for violation in raised.value.violations)


async def test_an_unknown_asset_is_reported_by_the_validator(sandbox: RenderSandbox, tmp_path: Path) -> None:
    narration = golden_narration()
    html = golden_html().replace(str(IMAGE_ID), "0199eb00-0000-7000-8000-0000000000ee")

    report = await validate_composition(
        sandbox, html, narration, [Aspect.LANDSCAPE], seed=SEED, media=staged_media(tmp_path)
    )

    assert "asset_unknown" in {issue.code for issue in report.errors}
