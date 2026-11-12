from typing import cast

import pytest
from tests.integration.engine.render.support import TINY_COMPOSITION, tiny_narration
from tests.integration.engine.render.support_v1_2 import CLOCK_BASE_MS, SEED, composition, frame_hashes, page_spec

from motionile.engine.render.models import Aspect, LibraryUndeclaredError, NondeterministicLoopError, PageError
from motionile.engine.render.runtime.libraries import load_library_registry
from motionile.engine.render.sandbox import PageSpec, RenderSandbox

pytestmark = [pytest.mark.slow, pytest.mark.asyncio(loop_scope="module")]

TITLE = (
    'const title = document.createElement("p"); title.className = "mo-title"; title.textContent = "Traps"; '
    "ctx.root.append(title); ctx.timeline.from(title, { opacity: 0, y: 40, duration: 1 });"
)


async def test_a_gsap_scene_runs_on_runtime_one_two_with_its_loop_parked_at_load(sandbox: RenderSandbox) -> None:
    async with sandbox.page(page_spec(composition(TITLE))) as page:
        info = page.composition
        trapped = cast("dict[str, int]", await page.evaluate("() => window.__composition.trapped"))
        hashes = await frame_hashes(page)

    assert info is not None
    assert info.runtime == "1.2"
    assert info.state.error() is None
    assert trapped["load"] >= 1
    assert hashes[0] == hashes[4]
    assert hashes[1] == hashes[3]
    assert hashes[0] != hashes[1]


async def test_an_animation_frame_requested_while_building_fails_the_page(sandbox: RenderSandbox) -> None:
    spec = page_spec(composition("window.requestAnimationFrame(() => undefined);"))

    with pytest.raises(NondeterministicLoopError) as raised:
        async with sandbox.page(spec):
            pass

    assert raised.value.code == "nondeterministic_loop"
    assert raised.value.loops == ("requestAnimationFrame during build in scene main",)


async def test_a_timer_started_by_an_adapter_seek_fails_that_seek(sandbox: RenderSandbox) -> None:
    build = 'Motionile.adapt("ticker", {}, { seek: () => { window.setInterval(() => undefined, 16); } });'

    async with sandbox.page(page_spec(composition(build))) as page:
        with pytest.raises(NondeterministicLoopError) as raised:
            await page.seek(500)

    assert raised.value.loops == ("setInterval during seek in scene main through the ticker adapter",)


async def test_dates_and_performance_read_the_time_of_the_last_seek(sandbox: RenderSandbox) -> None:
    async with sandbox.page(page_spec(composition(TITLE))) as page:
        await page.seek(1234)
        clock = cast("list[float]", await page.evaluate("() => [Date.now(), new Date().getTime(), performance.now()]"))
        await page.seek(40)
        later = cast("list[float]", await page.evaluate("() => [Date.now(), performance.now()]"))

    assert clock == [CLOCK_BASE_MS + 1234, CLOCK_BASE_MS + 1234, 1234]
    assert later == [CLOCK_BASE_MS + 40, 40]


async def test_offscreen_canvas_is_unavailable_in_every_runtime(sandbox: RenderSandbox) -> None:
    probe = "() => [typeof OffscreenCanvas, typeof HTMLCanvasElement.prototype.transferControlToOffscreen]"
    legacy = PageSpec(html=TINY_COMPOSITION, narration=tiny_narration(), aspect=Aspect.LANDSCAPE, seed=SEED)

    async with sandbox.page(legacy) as page:
        legacy_types = await page.evaluate(probe)
    async with sandbox.page(page_spec(composition(TITLE))) as page:
        current_types = await page.evaluate(probe)

    assert legacy_types == ["undefined", "undefined"]
    assert current_types == ["undefined", "undefined"]


async def test_a_legacy_page_has_no_adapter_hook_and_seeks_as_before(sandbox: RenderSandbox) -> None:
    legacy = PageSpec(html=TINY_COMPOSITION, narration=tiny_narration(), aspect=Aspect.LANDSCAPE, seed=SEED)

    async with sandbox.page(legacy) as page:
        hook = await page.evaluate("() => typeof window.__mo_seekAdapters")
        result = await page.evaluate("(timeMs) => window.__motionileSandbox.seek(timeMs)", 100)

    assert hook == "undefined"
    assert result == 0


async def test_library_scripts_loaded_before_the_runtime_are_refused(sandbox: RenderSandbox) -> None:
    gsap = load_library_registry().script_tags(["gsap"])[0]
    early = f'<script src="{gsap.url}" integrity="{gsap.integrity}" crossorigin="anonymous"></script>'

    with pytest.raises(PageError, match=r"Load motionile\.js before the library scripts: gsap"):
        async with sandbox.page(page_spec(composition(TITLE, before_runtime=early))):
            pass


async def test_a_helper_for_an_undeclared_library_is_refused(sandbox: RenderSandbox) -> None:
    with pytest.raises(LibraryUndeclaredError, match="library_undeclared") as raised:
        async with sandbox.page(page_spec(composition("ctx.canvas(() => undefined);"))):
            pass

    assert raised.value.code == "library_undeclared"


async def test_a_helper_called_after_the_build_is_refused(sandbox: RenderSandbox) -> None:
    build = "let late = false; ctx.canvas(() => { if (!late) { late = true; ctx.canvas(() => undefined); } });"

    async with sandbox.page(page_spec(composition(build, libraries=["canvas2d"]))) as page:
        with pytest.raises(PageError, match="can only be called while scene"):
            await page.seek(100)


async def test_an_unknown_library_name_is_refused(sandbox: RenderSandbox) -> None:
    html = composition(TITLE).replace("libraries: []", 'libraries: ["jquery"]')

    with pytest.raises(PageError, match="library_unknown"):
        async with sandbox.page(page_spec(html)):
            pass
