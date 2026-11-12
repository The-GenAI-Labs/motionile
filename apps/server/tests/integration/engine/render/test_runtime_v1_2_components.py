import hashlib
from dataclasses import replace
from pathlib import Path

import pytest
from tests.component_goldens import (
    COMPONENT_GOLDENS,
    SERVER_ROOT,
    ComponentGolden,
    GoldenScene,
    GoldenStoryboard,
    load_component_golden,
    runtime_asset_payload,
    staged_media,
)
from tests.fakes.render import RecordingSinks

from motionile.engine.ai.scenes.composer import compose
from motionile.engine.ai.scenes.models import SceneModuleV2
from motionile.engine.ai.scenes.style_tokens import STYLE_TOKEN_SETS
from motionile.engine.render.capture import CaptureHooks, CaptureRequest, capture_aspect
from motionile.engine.render.media import RenderMedia
from motionile.engine.render.models import Aspect, RenderEngineConfig
from motionile.engine.render.sandbox import PageSpec, RenderSandbox, SandboxPage
from motionile.engine.render.sanitize import sanitize_composition
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration
from motionile.engine.render.validate import validate_composition

pytestmark = [pytest.mark.slow, pytest.mark.asyncio(loop_scope="module")]

SEED = 20261112
PREVIEW_ROOT = SERVER_ROOT / "test-results" / "render-components"
SAMPLE_FRACTIONS = (0.2, 0.55, 0.95)
PREVIEW_FRACTION = 0.95
CAPTURE_FPS = 5


def golden_media(golden: ComponentGolden, directory: Path) -> RenderMedia | None:
    return staged_media(directory) if golden.staged_media else None


def sample_times(golden: ComponentGolden) -> list[int]:
    return [
        int(scene.start_ms + scene.duration_ms * fraction)
        for scene in golden.narration().scenes
        for fraction in SAMPLE_FRACTIONS
    ]


async def hashes_at(page: SandboxPage, times: list[int]) -> list[str]:
    return [hashlib.sha256(await page.capture_at(time_ms)).hexdigest() for time_ms in times]


async def write_previews(page: SandboxPage, golden: ComponentGolden, aspect: Aspect) -> None:
    directory = PREVIEW_ROOT / golden.name
    directory.mkdir(parents=True, exist_ok=True)
    label = aspect.value.replace(":", "x")
    for scene in golden.narration().scenes:
        picture = await page.capture_at(int(scene.start_ms + scene.duration_ms * PREVIEW_FRACTION))
        (directory / f"{label}-{scene.id}.png").write_bytes(picture)


@pytest.mark.parametrize("name", COMPONENT_GOLDENS)
async def test_a_component_golden_is_clean_and_valid_in_every_aspect(
    sandbox: RenderSandbox, tmp_path: Path, name: str
) -> None:
    golden = load_component_golden(name)
    sanitized = sanitize_composition(golden.committed_html(), scene_ids=golden.scene_ids)

    report = await validate_composition(
        sandbox,
        sanitized.html,
        golden.narration(),
        list(Aspect),
        seed=SEED,
        media=golden_media(golden, tmp_path),
        runtime_assets=golden.runtime_asset_payloads(),
    )

    assert sanitized.findings == ()
    assert report.errors == ()
    assert report.warnings == ()
    assert report.stats.aspects == len(Aspect)


@pytest.mark.parametrize("aspect", list(Aspect))
@pytest.mark.parametrize("name", COMPONENT_GOLDENS)
async def test_two_pages_of_a_component_golden_render_identical_samples(
    sandbox: RenderSandbox, tmp_path: Path, name: str, aspect: Aspect
) -> None:
    golden = load_component_golden(name)
    spec = PageSpec(
        golden.committed_html(),
        golden.narration(),
        aspect,
        SEED,
        media=golden_media(golden, tmp_path),
        runtime_assets=golden.runtime_asset_payloads(),
    )
    times = sample_times(golden)

    async with sandbox.page(spec) as page:
        info = page.composition
        first = await hashes_at(page, times)
        await write_previews(page, golden, aspect)
    async with sandbox.page(spec) as page:
        second = await hashes_at(page, times)

    declared = {(module.scene_id, component.id) for module in golden.modules for component in module.components}
    assert info is not None
    assert info.runtime == "1.2"
    assert info.state.error() is None
    assert info.unknown_assets == ()
    assert {(item.scene, item.id) for item in info.components} >= declared
    assert first == second
    assert len(set(first)) > len(golden.modules)


@pytest.mark.parametrize("name", COMPONENT_GOLDENS)
async def test_two_captures_of_a_component_golden_are_frame_identical(
    sandbox: RenderSandbox, config: RenderEngineConfig, tmp_path: Path, name: str
) -> None:
    golden = load_component_golden(name)
    request = CaptureRequest(
        golden.committed_html(),
        golden.narration(),
        Aspect.LANDSCAPE,
        SEED,
        media=golden_media(golden, tmp_path),
        runtime_assets=golden.runtime_asset_payloads(),
    )
    single = replace(config, fps=CAPTURE_FPS, chunk_seconds=2, parallel_pages=1)

    first_sinks = RecordingSinks()
    first = await capture_aspect(sandbox, request, single, first_sinks, CaptureHooks())
    second_sinks = RecordingSinks()
    second = await capture_aspect(sandbox, request, single, second_sinks, CaptureHooks())

    frames = first_sinks.hashes_by_frame(first.chunks)
    assert len(frames) == first.total_frames
    assert frames == second_sinks.hashes_by_frame(second.chunks)


CURATED_MODULES = (
    SceneModuleV2.model_validate(
        {
            "version": 2,
            "sceneId": "phone",
            "libraries": ["three"],
            "builder": 'ctx.use("device");',
            "components": [
                {
                    "id": "device",
                    "name": "deviceMockup3D",
                    "props": {"device": "phone", "model": "device-phone", "environment": "env-studio"},
                }
            ],
        }
    ),
    SceneModuleV2.model_validate(
        {
            "version": 2,
            "sceneId": "laptop",
            "libraries": ["three"],
            "builder": 'ctx.use("device");',
            "components": [
                {"id": "device", "name": "deviceMockup3D", "props": {"device": "laptop", "model": "device-laptop"}}
            ],
        }
    ),
)
CURATED_TEXT = {
    "phone": "The curated phone model turns slowly in the studio light.",
    "laptop": "The curated laptop shows the same screen.",
}


@pytest.mark.parametrize("aspect", list(Aspect))
async def test_curated_device_models_render_identical_frames(sandbox: RenderSandbox, aspect: Aspect) -> None:
    storyboard = GoldenStoryboard(
        title="Curated devices",
        language="en",
        aspects=("16:9", "9:16", "1:1"),
        scenes=tuple(GoldenScene(module.scene_id) for module in CURATED_MODULES),
    )
    html = compose(list(CURATED_MODULES), storyboard, STYLE_TOKEN_SETS["minimal-dark"])
    narration = build_synthetic_narration([SyntheticScene(scene_id, text) for scene_id, text in CURATED_TEXT.items()])
    assets = {slug: runtime_asset_payload(slug) for slug in ("device-phone", "device-laptop", "env-studio")}
    spec = PageSpec(html, narration, aspect, SEED, runtime_assets=assets)
    times = [
        int(scene.start_ms + scene.duration_ms * fraction)
        for scene in narration.scenes
        for fraction in SAMPLE_FRACTIONS
    ]

    async with sandbox.page(spec) as page:
        info = page.composition
        forward = await hashes_at(page, times)
        backward = await hashes_at(page, list(reversed(times)))

    assert info is not None
    assert info.unknown_assets == ()
    assert info.state.error() is None
    assert tuple(adapter.kind for adapter in info.adapters) == ("three", "three")
    assert forward == list(reversed(backward))
