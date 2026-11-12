from pathlib import Path

from motionile.engine.ai.scenes.composer import LibrarySources
from motionile.engine.render.library_rules import LibraryFileRule, LibraryRule, LibraryRules, library_file_url
from motionile.engine.render.runtime.components import ComponentCatalog, load_component_catalog_from

COMPONENT_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "components"
FAKE_SHA384 = "A" * 64


def library_file(name: str, version: str, path: str, kind: str, size: int) -> LibraryFileRule:
    return LibraryFileRule(
        path=path, url=library_file_url(name, version, path), sha384=FAKE_SHA384, kind=kind, size=size
    )


def library_rule(  # noqa: PLR0913
    name: str,
    *,
    version: str = "1.0.0",
    weight: int = 1,
    load_order: int = 10,
    adapter: str | None = None,
    exposed: frozenset[str] = frozenset(),
    hidden: frozenset[str] = frozenset(),
    banned: frozenset[str] = frozenset(),
    webgl: bool = False,
    files: tuple[tuple[str, str, int], ...] = (),
) -> LibraryRule:
    return LibraryRule(
        name=name,
        version=version,
        weight=weight,
        load_order=load_order,
        adapter=adapter,
        globals=exposed | hidden,
        exposed_globals=exposed,
        banned_apis=banned,
        capabilities=frozenset({"webgl"}) if webgl else frozenset(),
        files=tuple(library_file(name, version, path, kind, size) for path, kind, size in files),
    )


def fixture_rules() -> LibraryRules:
    rules = [
        library_rule(
            "gsap",
            version="3.15.0",
            load_order=0,
            exposed=frozenset({"gsap"}),
            files=(("gsap.min.js", "script", 70_000),),
        ),
        library_rule(
            "three",
            version="0.186.1",
            weight=6,
            load_order=60,
            adapter="three",
            exposed=frozenset({"THREE"}),
            banned=frozenset({"Clock", "Timer", "setAnimationLoop"}),
            webgl=True,
            files=(("three.min.js", "script", 800_000),),
        ),
        library_rule(
            "d3",
            load_order=20,
            exposed=frozenset({"d3"}),
            banned=frozenset({"shuffle", "timer", "transition"}),
            files=(("d3.min.js", "script", 120_000),),
        ),
        library_rule(
            "lottie",
            version="5.13.0",
            weight=2,
            load_order=40,
            adapter="lottie",
            hidden=frozenset({"lottie", "bodymovin"}),
            banned=frozenset({"useWebWorker"}),
            files=(("lottie_light.min.js", "script", 170_000),),
        ),
        library_rule(
            "katex",
            version="0.19.1",
            load_order=30,
            exposed=frozenset({"katex"}),
            files=(("katex.min.css", "style", 25_000), ("katex.min.js", "script", 270_000)),
        ),
        library_rule("canvas2d", version="1", weight=2, load_order=5, adapter="canvas2d"),
        library_rule(
            "noise",
            version="4.0.3",
            load_order=15,
            hidden=frozenset({"MotionileNoise"}),
            files=(("noise.min.js", "script", 5_000),),
        ),
        library_rule(
            "pixi",
            version="8.22.0",
            weight=4,
            load_order=50,
            adapter="pixi",
            exposed=frozenset({"PIXI"}),
            banned=frozenset({"Ticker"}),
            webgl=True,
            files=(("pixi.min.js", "script", 5_500_000),),
        ),
    ]
    return LibraryRules(rules={rule.name: rule for rule in rules})


def fixture_catalog() -> ComponentCatalog:
    return load_component_catalog_from(COMPONENT_FIXTURES)


def fixture_sources() -> LibrarySources:
    return LibrarySources(fixture_rules(), fixture_catalog())
