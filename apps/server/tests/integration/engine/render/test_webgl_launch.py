from pathlib import Path

import pytest
from playwright.async_api import Error as PlaywrightError
from tests.integration.engine.render.support import leftover_processes, render_config

from motionile.engine.ffmpeg import FfmpegTools
from motionile.engine.render.models import Aspect
from motionile.engine.render.sandbox import PageSpec, RenderSandbox
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration

pytestmark = [pytest.mark.slow, pytest.mark.asyncio(loop_scope="function")]

NARRATION = build_synthetic_narration([SyntheticScene("one", "one two three")])
THREE_URL = "https://runtime.motionile.local/v1.2/libraries/three@0.186.1/three.min.js"


async def started(sandbox: RenderSandbox) -> RenderSandbox:
    try:
        return await sandbox.start()
    except PlaywrightError as error:
        pytest.skip(f"Chromium is not available: {error.message.splitlines()[0]}")


async def test_the_webgl_browser_offers_webgl2_and_keeps_the_sandbox(tools: FfmpegTools, tmp_path: Path) -> None:
    sandbox = await started(RenderSandbox(render_config(tools, tmp_path, webgl=True)))
    try:
        browser, webgl = await sandbox.browser_for(
            PageSpec(html=f'<script src="{THREE_URL}"></script>', narration=NARRATION, aspect=Aspect.SQUARE, seed=1)
        )
        assert webgl is True
        assert browser.is_connected()
        assert sandbox.webgl_available is True
    finally:
        await sandbox.close()
    assert await leftover_processes(sandbox.process_marker) == []


async def test_compositions_without_libraries_never_launch_the_webgl_browser(
    tools: FfmpegTools, tmp_path: Path
) -> None:
    sandbox = await started(RenderSandbox(render_config(tools, tmp_path)))
    try:
        _, webgl = await sandbox.browser_for(
            PageSpec(html="<html></html>", narration=NARRATION, aspect=Aspect.SQUARE, seed=1)
        )
        assert webgl is False
        assert sandbox.webgl_available is None
    finally:
        await sandbox.close()
