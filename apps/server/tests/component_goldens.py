import io
import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from uuid import UUID

from PIL import Image

from motionile.engine.ai.job_options import AspectName
from motionile.engine.ai.scenes.composer import compose
from motionile.engine.ai.scenes.models import SceneModuleV2
from motionile.engine.ai.scenes.style_tokens import STYLE_TOKEN_SETS
from motionile.engine.audio.models import WordTiming
from motionile.engine.audio.narration import SceneAudio, assemble_narration, silent_scene
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.brand import BrandPalette, BrandTokens, CaptionStyle, EndCard, IntroSpec, LogoRef, Watermark
from motionile.engine.render.media import (
    BRAND_INTRO_SCENE_ID,
    BRAND_OUTRO_SCENE_ID,
    RenderMedia,
    StagedFile,
    StagedImage,
    StagedSequence,
)
from motionile.engine.render.sandbox import RuntimeAssetKind, RuntimeAssetPayload
from motionile.engine.render.synthetic import SCENE_LEAD_OUT_MS, word_duration_ms

SERVER_ROOT = Path(__file__).resolve().parents[1]
GOLDEN_ROOT = SERVER_ROOT / "tests" / "fixtures" / "compositions" / "v1_2" / "components"
SEED_ROOT = SERVER_ROOT / "seeds" / "runtime_assets"
COMPONENT_GOLDENS = ("text", "layout", "data", "tech", "math", "media", "three-d", "style")
ALL_ASPECTS: tuple[AspectName, ...] = ("16:9", "9:16", "1:1")
SCENES_FILE = "scenes.json"
NARRATION_FILE = "narration.json"
COMPOSITION_FILE = "composition.html"
PADDING_MS = 400
RENDER_ID = UUID("0199eb00-0000-7000-8000-0000000000c0")
IMAGE_ID = UUID("0199eb00-0000-7000-8000-0000000000c1")
SEQUENCE_ID = UUID("0199eb00-0000-7000-8000-0000000000c2")
LOGO_ID = UUID("0199eb00-0000-7000-8000-0000000000c3")
SEQUENCE_FRAMES = 12
SEQUENCE_FPS = 15
RUNTIME_ASSET_TYPES: dict[str, tuple[RuntimeAssetKind, str]] = {
    ".json": ("lottie", "application/json"),
    ".glb": ("gltf", "model/gltf-binary"),
    ".png": ("texture", "image/png"),
    ".jpg": ("environment", "image/jpeg"),
}
STYLE = "minimal-dark"


@dataclass(frozen=True)
class GoldenScene:
    id: str


@dataclass(frozen=True)
class GoldenStoryboard:
    title: str
    language: str
    aspects: tuple[AspectName, ...]
    scenes: tuple[GoldenScene, ...]


@dataclass(frozen=True)
class ComponentGolden:
    name: str
    title: str
    modules: tuple[SceneModuleV2, ...]
    texts: dict[str, str]
    branded: bool
    staged_media: bool
    runtime_assets: tuple[str, ...]
    intro_ms: int
    outro_ms: int

    @property
    def directory(self) -> Path:
        return GOLDEN_ROOT / self.name

    @property
    def scene_ids(self) -> list[str]:
        leading = [BRAND_INTRO_SCENE_ID] if self.branded else []
        trailing = [BRAND_OUTRO_SCENE_ID] if self.branded else []
        return [*leading, *(module.scene_id for module in self.modules), *trailing]

    def storyboard(self) -> GoldenStoryboard:
        scenes = tuple(GoldenScene(module.scene_id) for module in self.modules)
        return GoldenStoryboard(title=self.title, language="en", aspects=ALL_ASPECTS, scenes=scenes)

    def narration(self) -> NarrationDocument:
        scenes: list[SceneAudio] = []
        if self.branded:
            scenes.append(silent_scene(BRAND_INTRO_SCENE_ID, self.intro_ms))
        for module in self.modules:
            text = self.texts[module.scene_id]
            words: list[WordTiming] = []
            cursor = 0
            for word in text.split():
                words.append(WordTiming(word, cursor, cursor + word_duration_ms(word)))
                cursor += word_duration_ms(word)
            scenes.append(SceneAudio(module.scene_id, text, cursor + SCENE_LEAD_OUT_MS, tuple(words)))
        if self.branded:
            scenes.append(silent_scene(BRAND_OUTRO_SCENE_ID, self.outro_ms))
        return assemble_narration(scenes, PADDING_MS)

    def compose(self) -> str:
        brand = brand_tokens() if self.branded else None
        return compose(list(self.modules), self.storyboard(), STYLE_TOKEN_SETS[STYLE], brand=brand)

    def committed_html(self) -> str:
        return (self.directory / COMPOSITION_FILE).read_text(encoding="utf-8")

    def runtime_asset_payloads(self) -> dict[str, RuntimeAssetPayload]:
        return {slug: runtime_asset_payload(slug) for slug in self.runtime_assets}


def load_component_golden(name: str) -> ComponentGolden:
    directory = GOLDEN_ROOT / name
    scenes = cast("list[dict[str, Any]]", json.loads((directory / SCENES_FILE).read_text(encoding="utf-8")))
    narration = cast("dict[str, Any]", json.loads((directory / NARRATION_FILE).read_text(encoding="utf-8")))
    brand = cast("dict[str, int] | None", narration.get("brand"))
    return ComponentGolden(
        name=name,
        title=str(narration["title"]),
        modules=tuple(SceneModuleV2.model_validate({"version": 2, **scene}) for scene in scenes),
        texts={str(item["sceneId"]): str(item["text"]) for item in narration["scenes"]},
        branded=brand is not None,
        staged_media=bool(narration.get("media", False)),
        runtime_assets=tuple(str(slug) for slug in narration.get("runtimeAssets", [])),
        intro_ms=0 if brand is None else int(brand["introMs"]),
        outro_ms=0 if brand is None else int(brand["outroMs"]),
    )


def runtime_asset_payload(slug: str) -> RuntimeAssetPayload:
    directory = SEED_ROOT / slug
    files = sorted(path for path in directory.glob("asset.*") if path.suffix in RUNTIME_ASSET_TYPES)
    if len(files) != 1:
        raise FileNotFoundError(f"The runtime asset seed {slug} has no single asset file")
    kind, content_type = RUNTIME_ASSET_TYPES[files[0].suffix]
    return RuntimeAssetPayload(kind, content_type, files[0].read_bytes())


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


def encoded(image: Image.Image, image_format: str) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=image_format)
    return buffer.getvalue()


def landscape_picture(size: tuple[int, int]) -> bytes:
    width, height = size
    picture = Image.new("RGB", size, (24, 52, 88))
    for row in range(height // 2, height):
        shade = 40 + (row * 60) // height
        for column in range(0, width, 4):
            picture.putpixel((column, row), (shade, 90, 120))
    return encoded(picture, "WEBP")


def staged_media(directory: Path) -> RenderMedia:
    directory.mkdir(parents=True, exist_ok=True)
    variants: dict[str, StagedFile] = {}
    for label, size in (("16x9", (960, 540)), ("9x16", (540, 960)), ("1x1", (720, 720))):
        path = directory / f"lake-{label}.webp"
        path.write_bytes(landscape_picture(size))
        variants[label] = StagedFile(path, "image/webp")
    frames = directory / "waves.webps"
    frames.write_bytes(
        b"".join(
            encoded(Image.new("RGB", (640, 360), (index * 18, 90, 160)), "WEBP") for index in range(SEQUENCE_FRAMES)
        )
    )
    logo = directory / "logo.png"
    logo.write_bytes(encoded(Image.new("RGBA", (400, 200), (255, 200, 87, 255)), "PNG"))
    return RenderMedia(
        render_id=RENDER_ID,
        brand=brand_tokens(),
        credits=("Photo by Test Author on Pexels",),
        images={
            IMAGE_ID: StagedImage(IMAGE_ID, "illustration", "A calm lake", 960, 540, variants),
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
                SEQUENCE_FRAMES,
                SEQUENCE_FRAMES * 1000 // SEQUENCE_FPS,
                StagedFile(frames, "image/webp"),
            )
        },
    )


def component_names(goldens: Sequence[ComponentGolden]) -> set[str]:
    return {component.name for golden in goldens for module in golden.modules for component in module.components}


def write_component_goldens() -> list[Path]:
    written: list[Path] = []
    for name in COMPONENT_GOLDENS:
        golden = load_component_golden(name)
        target = golden.directory / COMPOSITION_FILE
        target.write_text(golden.compose(), encoding="utf-8", newline="\n")
        written.append(target)
    return written
