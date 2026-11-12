from dataclasses import dataclass

import pytest
from tests.integration.engine.render.support import Canary
from tests.integration.engine.render.support_v1_2 import composition, page_spec

from motionile.engine.render.models import SandboxError
from motionile.engine.render.sandbox import RenderSandbox

pytestmark = [pytest.mark.slow, pytest.mark.asyncio(loop_scope="module")]

AUTHORITY = "__CANARY__"
NETWORK = "network_violation"


@dataclass(frozen=True)
class LibraryAttempt:
    libraries: tuple[str, ...]
    build: str


ATTEMPTS = {
    "three texture": LibraryAttempt(
        ("three",),
        f'const three = ctx.three({{}}); new three.THREE.TextureLoader().load("http://{AUTHORITY}/texture.png");',
    ),
    "three model": LibraryAttempt(
        ("three",),
        "const three = ctx.three({}); "
        f'new three.THREE.GLTFLoader().load("http://{AUTHORITY}/model.glb", () => undefined);',
    ),
    "three font": LibraryAttempt(
        ("three",),
        "const three = ctx.three({}); "
        f'new three.THREE.FontLoader().load("http://{AUTHORITY}/font.json", () => undefined);',
    ),
    "pixi asset": LibraryAttempt(
        ("pixi",),
        f'ctx.pixi(() => {{ PIXI.Assets.load("http://{AUTHORITY}/sprite.png"); }});',
    ),
    "injected script": LibraryAttempt(
        ("three",),
        'const script = document.createElement("script"); '
        f'script.src = "http://{AUTHORITY}/library.js"; document.head.append(script);',
    ),
    "stylesheet font": LibraryAttempt(
        ("katex",),
        'const style = document.createElement("style"); '
        f'style.textContent = "@font-face {{ font-family: probe; src: url(http://{AUTHORITY}/font.woff2); }}"; '
        'document.head.append(style); const label = document.createElement("p"); '
        'label.style.fontFamily = "probe"; label.textContent = "probe"; ctx.root.append(label); '
        'ctx.root.append(ctx.katex("x^2"));',
    ),
    "worker": LibraryAttempt(
        ("three",),
        f'new Worker("http://{AUTHORITY}/worker.js");',
    ),
}


async def attempt(sandbox: RenderSandbox, html: str) -> str:
    try:
        async with sandbox.page(page_spec(html)) as page:
            await page.capture_at(500)
            await page.capture_at(1500)
            page.check()
    except SandboxError as error:
        return error.code
    return "completed"


@pytest.mark.parametrize("name", sorted(ATTEMPTS))
async def test_a_library_load_from_the_network_is_refused_with_zero_outbound_requests(
    sandbox: RenderSandbox, canary: Canary, name: str
) -> None:
    case = ATTEMPTS[name]
    html = composition(case.build.replace(AUTHORITY, canary.authority), libraries=case.libraries)

    outcome = await attempt(sandbox, html)

    assert outcome == NETWORK
    assert canary.hits == []
