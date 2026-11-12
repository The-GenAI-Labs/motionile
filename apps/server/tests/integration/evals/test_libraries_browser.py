from pathlib import Path
from typing import Final

import pytest
from tests.scene_support import narration_for

from evals.libraries.assets import staged_payloads
from evals.libraries.checker import LibraryChecker, capture_times, identical_share, render_frames
from evals.sync.fixtures import fixture_module, fixture_storyboard
from motionile.engine.ai.scenes.composer import compose
from motionile.engine.ai.scenes.models import SceneModuleV2
from motionile.engine.ai.scenes.style_tokens import DEFAULT_STYLE_TOKENS
from motionile.engine.render.sandbox import RenderSandbox

pytestmark = [pytest.mark.slow, pytest.mark.asyncio(loop_scope="module")]

FIXTURES: Final = Path(__file__).resolve().parents[2] / "fixtures" / "llm" / "scene"
LIBRARY_FIXTURES: Final = (
    "library-3d",
    "library-chart",
    "library-equation",
    "library-icon",
    "library-particles",
    "library-sketch",
    "library-pattern",
)
TEXT: Final = (
    "So the result passes every check, and therefore the latency across Asia, Europe and America stays low today"
)


def library_module(name: str, scene_id: str) -> SceneModuleV2:
    text = (FIXTURES / f"{name}.json").read_text(encoding="utf-8").replace("{{sceneId}}", scene_id)
    return SceneModuleV2.model_validate_json(text)


def library_composition(name: str) -> str:
    plain = fixture_module("default", "plain")
    upgraded = SceneModuleV2.model_validate({**plain.model_dump(by_alias=True), "version": 2})
    return compose(
        [library_module(name, "library"), upgraded], fixture_storyboard(["library", "plain"]), DEFAULT_STYLE_TOKENS
    )


@pytest.mark.parametrize("name", LIBRARY_FIXTURES)
async def test_each_library_fixture_validates_and_renders_identically_twice(sandbox: RenderSandbox, name: str) -> None:
    html = library_composition(name)
    narration = narration_for([("library", TEXT), ("plain", TEXT)])

    check = await LibraryChecker(sandbox).check(html, narration, ["16:9"])
    first = await render_frames(sandbox, html, narration, ["16:9"])
    second = await render_frames(sandbox, html, narration, ["16:9"])

    assert check.valid, [issue.code for issue in check.issues if issue.is_blocking]
    assert len(first) == len(capture_times(narration))
    assert identical_share(first, second) == 1.0


async def test_the_icon_composition_stages_its_curated_lottie_asset(sandbox: RenderSandbox) -> None:
    html = library_composition("library-icon")
    narration = narration_for([("library", TEXT), ("plain", TEXT)])

    check = await LibraryChecker(sandbox).check(html, narration, ["9:16"])

    assert set(staged_payloads(html)) == {"icon-check"}
    assert "asset_unknown" not in {issue.code for issue in check.issues}
