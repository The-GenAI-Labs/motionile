from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
import pytest_asyncio
from playwright.async_api import Error as PlaywrightError
from tests.integration.engine.render.support import render_config
from tests.integration.engine.render.support_v1_2 import composition, frame_hashes, page_spec

from motionile.engine.ffmpeg import FfmpegTools
from motionile.engine.render.models import Aspect, RenderLimits, SceneTooHeavyError
from motionile.engine.render.sandbox import RenderSandbox, UnknownAsset

pytestmark = [pytest.mark.slow, pytest.mark.asyncio(loop_scope="module")]

BOX_COMPONENT = (
    "<script>Motionile.components.box = (ctx, props, host) => { "
    'const label = document.createElement("p"); label.className = "mo-title"; label.textContent = props.label; '
    "host.append(label); const timeline = gsap.timeline(); "
    "timeline.from(label, { opacity: 0, x: -200, duration: 1 }); return { element: host, timeline }; };</script>"
)


@dataclass(frozen=True)
class AdapterCase:
    libraries: tuple[str, ...]
    build: str
    kinds: tuple[str, ...]
    moving: bool = True


CASES: dict[str, AdapterCase] = {
    "canvas2d": AdapterCase(
        ("canvas2d", "noise"),
        'ctx.canvas((g, t, api) => { g.fillStyle = "#4fb3ff"; '
        "g.fillRect(100 + t / 5, 300 + api.noise.noise2D(t / 1000, 0) * 100, 200, 200); "
        'g.fillStyle = "#ffffff"; g.fillRect(api.random() * 800, 50, 30, 30); });',
        ("canvas2d",),
    ),
    "three": AdapterCase(
        ("three",),
        "const three = ctx.three({ fov: 50 }, (t) => { cube.rotation.y = t / 1000; cube.rotation.x = t / 3000; }); "
        "const T = three.THREE; "
        "const cube = new T.Mesh(new T.BoxGeometry(2, 2, 2), new T.MeshNormalMaterial()); three.scene.add(cube);",
        ("three",),
    ),
    "three-gltf": AdapterCase(
        ("three",),
        "const three = ctx.three({ position: [0, 0, 4] }); const T = three.THREE; "
        "three.scene.add(new T.AmbientLight(0xffffff, 3)); three.scene.add(three.gltf('quad', { animation: 'spin' }));",
        ("three",),
    ),
    "three-texture": AdapterCase(
        ("three",),
        "const three = ctx.three({ position: [0, 0, 4] }, (t) => { plane.rotation.z = t / 2000; }); "
        "const T = three.THREE; const plane = new T.Mesh(new T.PlaneGeometry(2, 2), "
        "new T.MeshBasicMaterial({ map: three.texture('grid') })); three.scene.add(plane);",
        ("three",),
    ),
    "pixi": AdapterCase(
        ("pixi",),
        "let square; ctx.pixi((app) => { square = new PIXI.Graphics().rect(0, 0, 200, 200).fill(0xffaa00); "
        "app.stage.addChild(square); }, (t) => { square.x = t / 4; square.y = 300; });",
        ("pixi",),
    ),
    "pixi-particles": AdapterCase(
        ("pixi",),
        "let field; ctx.pixi((app) => { field = new PIXI.ParticleContainer({ dynamicProperties: { position: true } }); "
        "for (let index = 0; index < 50; index += 1) { field.addParticle(new PIXI.Particle({ "
        "texture: PIXI.Texture.WHITE, x: index * 30, y: 200, scaleX: 8, scaleY: 8 })); } "
        "app.stage.addChild(field); }, (t) => { field.particleChildren.forEach((particle, index) => { "
        "particle.y = 200 + ((t / 5 + index * 40) % 600); }); field.update(); });",
        ("pixi",),
    ),
    "lottie": AdapterCase(
        ("lottie",),
        'const host = ctx.lottie("dot", { loop: true }); host.style.width = "400px"; host.style.height = "400px"; '
        "ctx.root.append(host);",
        ("lottie",),
    ),
    "anime": AdapterCase(
        ("anime",),
        'const box = document.createElement("div"); box.style.cssText = "width:200px;height:200px;background:#fff"; '
        "ctx.root.append(box); "
        "ctx.anime((anime) => anime.createTimeline({ autoplay: false })"
        ".add(box, { translateX: 800, duration: 2000 }));",
        ("anime",),
    ),
    "katex": AdapterCase(
        ("katex",),
        'ctx.root.append(ctx.katex("e^{i\\\\pi} + 1 = 0", { displayMode: true }));',
        (),
        moving=False,
    ),
    "rough": AdapterCase(
        ("rough",),
        'const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); '
        'svg.setAttribute("width", "600"); svg.setAttribute("height", "400"); ctx.root.append(svg); '
        'svg.append(ctx.rough(svg, 7).rectangle(10, 10, 300, 200, { stroke: "#ffffff" }));',
        (),
        moving=False,
    ),
    "d3": AdapterCase(
        ("d3",),
        'const d3 = ctx.library("d3"); const x = d3.scaleLinear().domain([0, 1]).range([0, 800]); '
        'const bar = document.createElement("div"); bar.style.cssText = "height:40px;background:#fff"; '
        "bar.style.width = `${x(0.5)}px`; ctx.root.append(bar); ctx.timeline.from(bar, { scaleX: 0, duration: 1 });",
        (),
    ),
}


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def light_sandbox(tools: FfmpegTools, tmp_path_factory: pytest.TempPathFactory) -> AsyncIterator[RenderSandbox]:
    limits = RenderLimits(max_draw_calls=2, max_pixi_objects=5)
    started = RenderSandbox(render_config(tools, tmp_path_factory.mktemp("light"), limits=limits))
    try:
        await started.start()
    except PlaywrightError as error:
        pytest.skip(f"Chromium is not available: {error.message.splitlines()[0]}")
    yield started
    await started.close()


@pytest.mark.parametrize("name", list(CASES))
async def test_every_library_seeks_to_identical_frames_in_any_order(sandbox: RenderSandbox, name: str) -> None:
    case = CASES[name]
    spec = page_spec(composition(case.build, libraries=case.libraries))

    async with sandbox.page(spec) as page:
        info = page.composition
        forward = await frame_hashes(page)
    async with sandbox.page(spec) as page:
        backward = await frame_hashes(page, (1500, 600, 0))

    assert info is not None
    assert info.libraries == tuple(sorted(case.libraries))
    assert tuple(adapter.kind for adapter in info.adapters) == case.kinds
    assert info.state.error() is None
    assert forward[0] == forward[4] == backward[2]
    assert forward[1] == forward[3] == backward[0]
    assert forward[2] == backward[1]
    assert (forward[0] != forward[1]) is case.moving


@pytest.mark.parametrize("aspect", list(Aspect))
async def test_a_canvas_adapter_fills_the_stage_in_every_aspect(sandbox: RenderSandbox, aspect: Aspect) -> None:
    case = CASES["canvas2d"]
    spec = page_spec(composition(case.build, libraries=case.libraries), aspect)

    async with sandbox.page(spec) as page:
        size = await page.evaluate(
            "() => { const c = document.querySelector('canvas.mo-canvas'); return [c.width, c.height]; }"
        )

    viewport = aspect.spec.viewport
    assert size == [viewport.width, viewport.height]


async def test_a_component_mounts_from_the_scene_declaration(sandbox: RenderSandbox) -> None:
    html = composition(
        'ctx.use("hello").element.dataset.mounted = "yes";',
        components=[{"id": "hello", "name": "box", "props": {"label": "Hello"}}],
        head=BOX_COMPONENT,
    )

    async with sandbox.page(page_spec(html)) as page:
        mounted = await page.evaluate(
            "() => document.querySelector('.mo-component[data-mo-component-id=\"hello\"]').dataset.mounted"
        )
        hashes = await frame_hashes(page)
        info = page.composition

    assert mounted == "yes"
    assert info is not None
    assert [(item.id, item.name) for item in info.components] == [("hello", "box")]
    assert hashes[0] != hashes[1]
    assert hashes[1] == hashes[3]


async def test_missing_runtime_assets_are_reported_and_never_fetched(sandbox: RenderSandbox) -> None:
    html = composition(
        'const three = ctx.three({}); three.scene.add(three.gltf("absent")); ctx.root.append(ctx.lottie("gone"));',
        libraries=["three", "lottie"],
    )

    async with sandbox.page(page_spec(html)) as page:
        info = page.composition
        violations = page.violations

    assert info is not None
    assert info.unknown_assets == (UnknownAsset("main", "absent", "gltf"), UnknownAsset("main", "gone", "lottie"))
    assert violations == ()


async def test_a_three_scene_over_the_draw_call_limit_is_too_heavy(light_sandbox: RenderSandbox) -> None:
    build = (
        "const three = ctx.three({}); const T = three.THREE; "
        "for (let index = 0; index < 3; index += 1) { "
        "three.scene.add(new T.Mesh(new T.BoxGeometry(), new T.MeshBasicMaterial())); }"
    )

    async with light_sandbox.page(page_spec(composition(build, libraries=["three"]))) as page:
        with pytest.raises(SceneTooHeavyError) as raised:
            await page.seek(0)

    assert (raised.value.scene, raised.value.metric, raised.value.value, raised.value.limit) == (
        "main",
        "drawCalls",
        3,
        2,
    )


async def test_a_pixi_scene_over_the_object_limit_is_too_heavy(light_sandbox: RenderSandbox) -> None:
    build = (
        "ctx.pixi((app) => { for (let index = 0; index < 10; index += 1) { "
        "app.stage.addChild(new PIXI.Graphics().rect(index * 20, 0, 10, 10).fill(0xffffff)); } });"
    )

    async with light_sandbox.page(page_spec(composition(build, libraries=["pixi"]))) as page:
        with pytest.raises(SceneTooHeavyError) as raised:
            await page.seek(0)

    assert raised.value.metric == "pixiObjects"
    assert raised.value.limit == 5


async def test_adapter_frames_do_not_depend_on_the_page_that_renders_them(sandbox: RenderSandbox) -> None:
    case = CASES["three"]
    spec = page_spec(composition(case.build, libraries=case.libraries))
    times = (0, 400, 800, 1200, 1600)

    async with sandbox.page(spec) as single:
        sequential = await frame_hashes(single, times)
    halves: list[str] = []
    for chunk in (times[3:], times[:3]):
        async with sandbox.page(spec) as page:
            halves = [*(await frame_hashes(page, chunk)), *halves]

    assert sequential == halves
