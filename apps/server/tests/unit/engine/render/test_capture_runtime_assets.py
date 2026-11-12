from pathlib import Path

from tests.fakes.render import FakePageOpener, RecordingSinks

from motionile.engine.render.capture import CaptureRequest, capture_aspect
from motionile.engine.render.models import Aspect, RenderEngineConfig
from motionile.engine.render.sandbox import RuntimeAssetPayload
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration

NARRATION = build_synthetic_narration([SyntheticScene("a", "one two three four")])
ICON = RuntimeAssetPayload("lottie", "application/json", b'{"v":"5.7.0"}')


def config(tmp_path: Path) -> RenderEngineConfig:
    return RenderEngineConfig(fps=10, chunk_seconds=1, tail_ms=0, parallel_pages=2, work_directory=tmp_path)


async def test_every_capture_page_receives_the_runtime_assets(tmp_path: Path) -> None:
    opener = FakePageOpener()
    request = CaptureRequest(
        "<html></html>", NARRATION, Aspect.LANDSCAPE, 3, webgl=False, runtime_assets={"icon-check": ICON}
    )

    await capture_aspect(opener, request, config(tmp_path), RecordingSinks())

    assert opener.specs
    assert all(dict(spec.runtime_assets) == {"icon-check": ICON} for spec in opener.specs)


async def test_a_capture_without_runtime_assets_opens_pages_without_them(tmp_path: Path) -> None:
    opener = FakePageOpener()

    await capture_aspect(
        opener, CaptureRequest("<html></html>", NARRATION, Aspect.LANDSCAPE, 3), config(tmp_path), RecordingSinks()
    )

    assert all(not spec.runtime_assets for spec in opener.specs)
