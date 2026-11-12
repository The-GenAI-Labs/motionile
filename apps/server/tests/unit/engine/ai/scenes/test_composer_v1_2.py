import json
import re
from typing import Any
from uuid import UUID

from tests.library_support import fixture_rules, fixture_sources
from tests.scene_support import make_storyboard

from motionile.engine.ai.scenes.composer import choose_runtime, compose
from motionile.engine.ai.scenes.models import SceneModule, SceneModuleV2
from motionile.engine.ai.scenes.style_tokens import STYLE_TOKEN_SETS
from motionile.engine.brand import BrandPalette, BrandTokens, CaptionStyle, EndCard, IntroSpec, LogoRef
from motionile.engine.render.runtime import RuntimeVersion
from motionile.engine.render.sanitize import sanitize_composition

TOKENS = STYLE_TOKEN_SETS["minimal-dark"]
TIMELINE = "ctx.timeline.set(ctx.root, { opacity: 1 }, 0);"


def v2(scene_id: str, **fields: Any) -> SceneModuleV2:
    return SceneModuleV2.model_validate({"version": 2, "sceneId": scene_id, "builder": TIMELINE, **fields})


def head_of(html: str) -> list[str]:
    head = html.split("<head>", 1)[1].split("</head>", 1)[0]
    return [line for line in head.splitlines() if line.startswith(("<link", "<script", "<style"))]


def src_of(line: str) -> str:
    found = re.search(r'src="([^"]+)"', line)
    assert found is not None
    return found.group(1)


def test_v1_and_v1_1_choices_are_unchanged_without_v2_modules() -> None:
    v1 = [SceneModule(scene_id="a", builder=TIMELINE)]

    assert choose_runtime(None, (), v1) is RuntimeVersion.V1
    assert choose_runtime(None, ()) is RuntimeVersion.V1
    assert choose_runtime(None, (), [*v1, v2("b")]) is RuntimeVersion.V1_2


def test_the_v1_document_is_byte_identical_with_or_without_sources() -> None:
    modules = [SceneModule(scene_id="intro", builder=TIMELINE), SceneModule(scene_id="outro", builder=TIMELINE)]
    storyboard = make_storyboard(["intro", "outro"])

    assert compose(modules, storyboard, TOKENS) == compose(modules, storyboard, TOKENS, sources=fixture_sources())


def test_a_v2_module_moves_the_whole_document_to_runtime_1_2() -> None:
    modules = [
        SceneModule(scene_id="intro", builder=TIMELINE),
        v2(
            "globe",
            libraries=["three", "katex"],
            components=[{"id": "earth", "name": "globe3D", "props": {"turns": 1}}],
        ),
        v2("chart", libraries=["d3"], components=[{"id": "bars", "name": "barChart", "props": {"bars": []}}]),
    ]

    html = compose(modules, make_storyboard(["intro", "globe", "chart"]), TOKENS, sources=fixture_sources())

    head = head_of(html)
    base = "https://runtime.motionile.local/v1.2/"
    libraries = f"{base}libraries/"
    assert head[0] == f'<link rel="stylesheet" href="{base}base.css">'
    assert head[1] == (
        f'<link rel="stylesheet" href="{libraries}katex@0.19.1/katex.min.css" integrity="sha384-{"A" * 64}" '
        'crossorigin="anonymous">'
    )
    scripts = [line for line in head if line.startswith("<script")]
    sources = [src_of(line) for line in scripts]
    assert sources == [
        f"{base}motionile.js",
        f"{libraries}gsap@3.15.0/gsap.min.js",
        f"{libraries}d3@1.0.0/d3.min.js",
        f"{libraries}katex@0.19.1/katex.min.js",
        f"{libraries}three@0.186.1/three.min.js",
        f"{base}components/data.js",
        f"{base}components/three-d.js",
    ]
    assert all('integrity="sha384-' in line for line in scripts[1:5])
    assert not any("integrity" in line for line in (scripts[0], *scripts[5:]))
    assert "/v1/" not in html
    assert "/v1.1/" not in html


def test_scene_declarations_are_embedded_in_the_composition_config() -> None:
    modules = [
        v2(
            "code",
            components=[
                {"id": "snippet", "name": "codeBlock", "props": {"code": "x = '</script><!--'", "language": "python"}}
            ],
        ),
        SceneModule(scene_id="outro", builder=TIMELINE),
    ]

    html = compose(modules, make_storyboard(["code", "outro"]), TOKENS, sources=fixture_sources())

    assert "      libraries: []," in html
    line = next(line for line in html.splitlines() if line.startswith("      components: "))
    assert "</script>" not in line
    assert "<!--" not in line
    embedded = line.removeprefix("      components: ").removesuffix(",")
    payload = json.loads(embedded.replace("<\\/", "</").replace("<\\!--", "<!--"))
    props = payload[0]["props"]
    assert payload[0]["id"] == "snippet"
    assert props["code"] == "x = '</script><!--'"
    assert [piece["c"] for piece in props["highlighted"][0]] == ["name", "plain", "operator", "plain", "string"]


def test_v1_modules_inside_a_v1_2_document_have_no_declarations() -> None:
    html = compose(
        [SceneModule(scene_id="a", builder=TIMELINE), v2("b")],
        make_storyboard(["a", "b"]),
        TOKENS,
        sources=fixture_sources(),
    )
    registrations = html.split("scenes: [", 1)[1]

    assert registrations.count("libraries:") == 1
    assert registrations.index('id: "a"') < registrations.index("libraries:")


def test_the_composed_v1_2_document_passes_the_sanitizer() -> None:
    modules = [v2("globe", libraries=["three"]), v2("chart", libraries=["d3", "katex"])]
    html = compose(modules, make_storyboard(["globe", "chart"]), TOKENS, sources=fixture_sources())

    result = sanitize_composition(html, scene_ids=["globe", "chart"], libraries=fixture_rules())

    assert result.errors == ()
    assert result.runtime_version == "v1.2"
    assert set(result.libraries) == {"gsap", "three", "d3", "katex"}
    assert result.webgl is True


def test_the_real_registry_composes_documents_the_sanitizer_accepts() -> None:
    modules = [v2("chart", libraries=["d3", "rough"]), SceneModule(scene_id="outro", builder=TIMELINE)]
    html = compose(modules, make_storyboard(["chart", "outro"]), TOKENS)

    result = sanitize_composition(html, scene_ids=["chart", "outro"])

    assert result.errors == ()
    assert set(result.libraries) == {"gsap", "d3", "rough"}
    assert result.webgl is False


def brand_tokens(*, outro: bool) -> BrandTokens:
    return BrandTokens(
        palette=BrandPalette(
            background="#101010",
            surface="#202020",
            text="#fafafa",
            muted_text="#a0a0a0",
            accent="#33aaff",
            secondary="#ffaa33",
        ),
        heading_family="Poppins",
        body_family="Inter",
        logo=LogoRef(asset_id=UUID("0199eb00-0000-7000-8000-0000000000a3"), width=200, height=100),
        intro=IntroSpec(enabled=False),
        end_card=EndCard(enabled=outro, cta_text="Subscribe"),
        caption_style=CaptionStyle(font="inter", text_color="#ffffff", background_color="#000000"),
    )


def test_a_branded_v1_2_document_loads_the_end_card_component_for_the_outro() -> None:
    modules = [v2("a"), SceneModule(scene_id="b", builder=TIMELINE)]
    storyboard = make_storyboard(["a", "b"])

    with_outro = compose(modules, storyboard, TOKENS, brand=brand_tokens(outro=True), sources=fixture_sources())
    without = compose(modules, storyboard, TOKENS, brand=brand_tokens(outro=False), sources=fixture_sources())

    end_card = '<script src="https://runtime.motionile.local/v1.2/components/layout.js"></script>'
    assert end_card in with_outro
    assert 'data-scene="brand-outro"' in with_outro
    assert end_card not in without
