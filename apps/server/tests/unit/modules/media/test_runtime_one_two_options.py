from uuid import UUID

import pytest
from tests.fakes.settings import make_settings
from tests.unit.modules.media.render_support import render_options

from motionile.core.config import RenderSettings
from motionile.engine.media import SceneAssetRef
from motionile.engine.render.models import Aspect, RenderLimits
from motionile.engine.render.runtime import RuntimeVersion
from motionile.engine.render.sanitize import SanitizeResult
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration
from motionile.modules.media.composition_check import CheckMedia, CompositionCheckRequest
from motionile.modules.media.domain import Aspect as RenderAspect
from motionile.modules.media.pipeline.stages.prepare import runtime_problem
from motionile.modules.media.pipeline.toolchain import engine_config, render_limits, scene_budgets
from motionile.modules.media.render_options import RUNTIME_CHOICES, RenderOptions

OWNER = UUID("0199eb00-0000-7000-8000-0000000000f1")
V1_2_HTML = '<script src="https://runtime.motionile.local/v1.2/motionile.js"></script>'
V1_1_HTML = '<script src="https://runtime.motionile.local/v1.1/motionile.js"></script>'


def options(runtime: str, **overrides: object) -> RenderOptions:
    return render_options(runtimeVersion=runtime, **overrides)


def asset() -> SceneAssetRef:
    return SceneAssetRef(
        asset_id=UUID(int=7), kind="image", role="background", alt_text="Desk", variants={"16:9": UUID(int=8)}
    )


def test_runtime_one_two_is_a_render_choice() -> None:
    assert RUNTIME_CHOICES["1.2"] is RuntimeVersion.V1_2
    assert options("1.2").engine_runtime is RuntimeVersion.V1_2


def test_scene_assets_may_ride_on_runtime_one_one_or_one_two() -> None:
    assert options("1.2", assets=[asset().model_dump(by_alias=True, mode="json")]).assets
    assert options("1.1", assets=[asset().model_dump(by_alias=True, mode="json")]).assets


@pytest.mark.parametrize(
    ("found", "chosen", "problem"),
    [
        ("v1.2", "1.2", False),
        ("v1.2", "1", True),
        ("v1.2", "1.1", True),
        ("v1", "1", False),
        ("v1.1", "1", False),
    ],
)
def test_a_v1_2_composition_needs_the_v1_2_runtime_choice(found: str, chosen: str, problem: bool) -> None:
    result = SanitizeResult(html="", findings=(), runtime_versions=(found,))

    assert (runtime_problem(result, options(chosen)) is not None) is problem


def test_media_options_still_need_their_runtime() -> None:
    result = SanitizeResult(html="", findings=(), runtime_versions=("v1.1",))

    assert runtime_problem(result, options("1.2", assets=[asset().model_dump(by_alias=True, mode="json")])) is not None


def test_engine_config_carries_the_webgl_caps_and_render_limits() -> None:
    render = RenderSettings(
        webgl_parallel_pages=3,
        webgl_page_memory_mb=1024,
        max_draw_calls=10,
        max_triangles=20,
        max_texture_bytes=2_097_152,
        max_pixi_objects=40,
        max_libraries_per_scene=2,
        max_library_bytes=1_000,
    )
    settings = make_settings().model_copy(update={"render": render})

    config = engine_config(settings, 30)

    assert config.webgl is False
    assert (config.webgl_parallel_pages, config.webgl_page_memory_mb) == (3, 1024)
    assert config.limits == RenderLimits(
        max_draw_calls=10, max_triangles=20, max_texture_bytes=2_097_152, max_pixi_objects=40
    )
    assert render_limits(settings) == config.limits
    budgets = scene_budgets(settings, 45)
    assert (budgets.max_libraries_per_scene, budgets.max_job_weight, budgets.max_library_bytes) == (2, 45, 1_000)


def test_render_settings_have_the_documented_defaults() -> None:
    render = RenderSettings()

    assert (render.max_libraries_per_scene, render.max_library_bytes) == (3, 6_291_456)
    assert (render.webgl_parallel_pages, render.webgl_page_memory_mb) == (2, 512)
    assert (render.max_draw_calls, render.max_triangles) == (400, 1_500_000)
    assert (render.max_texture_bytes, render.max_pixi_objects) == (268_435_456, 20_000)
    assert render.max_runtime_asset_bytes == 16_777_216


def test_composition_checks_stage_media_for_the_runtime_the_document_loads() -> None:
    narration = build_synthetic_narration([SyntheticScene("a", "one two three")])
    media = CheckMedia(owner_id=OWNER, assets=(asset(),))
    modern = CompositionCheckRequest(html=V1_2_HTML, narration=narration, aspects=(Aspect.LANDSCAPE,), media=media)
    older = CompositionCheckRequest(html=V1_1_HTML, narration=narration, aspects=(Aspect.LANDSCAPE,), media=media)

    assert modern.uses_libraries is True
    assert older.uses_libraries is False
    assert media.choices(modern.aspects, uses_libraries=True).runtime_version == "1.2"
    assert media.choices(older.aspects).runtime_version == "1.1"
    assert media.choices(older.aspects).aspects == [RenderAspect.LANDSCAPE]
