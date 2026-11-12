from typing import Any

from tests.library_support import fixture_catalog

from motionile.engine.ai.scenes.models import SceneModule, SceneModuleV2, StaticFinding, StaticFindingCode
from motionile.engine.ai.scenes.static_checks import check_scene_module
from motionile.engine.render.library_rules import load_library_rules


def v2(builder: str, *libraries: str) -> SceneModuleV2:
    return SceneModuleV2.model_validate(
        {"version": 2, "sceneId": "scene", "builder": builder, "libraries": list(libraries)}
    )


def check(module: SceneModule | SceneModuleV2, **options: Any) -> list[StaticFinding]:
    return check_scene_module(module, registry=load_library_rules(), components=fixture_catalog(), **options)


def found(findings: list[StaticFinding]) -> set[tuple[StaticFindingCode, str | None]]:
    return {(finding.code, finding.detail) for finding in findings}


def test_specific_banned_apis_of_the_real_registry_apply_as_member_names() -> None:
    builder = (
        "const clock = new THREE.Clock();\nconst loader = new THREE.TextureLoader();\nconst t = gsap.globalTimeline;"
    )

    assert found(check(v2(builder, "three"))) == {
        (StaticFindingCode.LIBRARY_BANNED_API, "Clock"),
        (StaticFindingCode.LIBRARY_BANNED_API, "TextureLoader"),
        (StaticFindingCode.LIBRARY_BANNED_API, "globalTimeline"),
    }


def test_broad_banned_names_apply_only_to_the_library_that_owns_them() -> None:
    allowed = (
        "const state = { now: 1, play: 2, update: 3, load: 4, start: 5 };\n"
        "const total = state.now + state.play + state.update + state.load + state.start;\n"
        "ctx.timeline.set(ctx.root, { opacity: total }, 0);"
    )

    assert check(v2(allowed, "d3", "anime", "three")) == []
    assert check(v2(allowed, "pixi", "lottie")) == []


def test_broad_banned_names_on_the_library_global_are_refused() -> None:
    builder = (
        "const a = d3.now();\n"
        "anime.engine.update();\n"
        "const { play } = anime;\n"
        "const b = THREE['load'];\n"
        "const c = (anime).engine;"
    )

    assert found(check(v2(builder, "d3", "anime", "three"))) == {
        (StaticFindingCode.LIBRARY_BANNED_API, "now"),
        (StaticFindingCode.LIBRARY_BANNED_API, "engine"),
        (StaticFindingCode.LIBRARY_BANNED_API, "update"),
        (StaticFindingCode.LIBRARY_BANNED_API, "play"),
        (StaticFindingCode.LIBRARY_BANNED_API, "load"),
    }


def test_broad_names_of_undeclared_libraries_are_not_banned() -> None:
    builder = "const anime = { engine: 1 };\nctx.timeline.set(ctx.root, { x: anime.engine }, 0);"

    assert check(v2(builder)) == []


def test_rough_needs_a_fixed_non_zero_seed() -> None:
    builder = (
        "const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');\n"
        "const good = rough.svg(svg, { options: { seed: 7 } });\n"
        "const missing = rough.svg(svg);\n"
        "const zero = rough.svg(svg, { options: { seed: 0 } });\n"
        "const generator = rough.generator({ options: { roughness: 1 } });\n"
        "good.rectangle(0, 0, 10, 10, { seed: 0 });\n"
        "const again = rough.newSeed();"
    )

    findings = check(v2(builder, "rough"))

    assert {(finding.code, finding.detail, finding.line) for finding in findings} == {
        (StaticFindingCode.LIBRARY_SEED_REQUIRED, "rough.svg", 3),
        (StaticFindingCode.LIBRARY_SEED_REQUIRED, "rough.svg", 4),
        (StaticFindingCode.LIBRARY_SEED_REQUIRED, "seed", 4),
        (StaticFindingCode.LIBRARY_SEED_REQUIRED, "rough.generator", 5),
        (StaticFindingCode.LIBRARY_SEED_REQUIRED, "seed", 6),
        (StaticFindingCode.LIBRARY_BANNED_API, "newSeed", 7),
    }


def test_seeded_context_helpers_are_deterministic_without_an_argument() -> None:
    builder = "const r = ctx.random();\nconst n = ctx.noise();\nconst svg = ctx.rough(ctx.root);"

    assert check(v2(builder, "noise", "rough")) == []
    assert found(check(v2(builder, "noise"))) == {(StaticFindingCode.LIBRARY_UNDECLARED, "rough")}


def test_lottie_auto_registration_classes_are_refused() -> None:
    builder = (
        "const el = document.createElement('div');\n"
        "el.classList.add('icon', 'lottie');\n"
        "el.setAttribute('class', 'bodymovin big');\n"
        "el.className = 'Lottie';\n"
        "el.classList.add('lottie-like');"
    )

    assert {(finding.code, finding.detail, finding.line) for finding in check(v2(builder, "lottie"))} == {
        (StaticFindingCode.LIBRARY_BANNED_API, "class:lottie", 2),
        (StaticFindingCode.LIBRARY_BANNED_API, "class:bodymovin", 3),
        (StaticFindingCode.LIBRARY_BANNED_API, "class:lottie", 4),
    }


def test_v1_modules_ignore_the_library_rules() -> None:
    v1 = SceneModule(scene_id="scene", builder="const el = document.createElement('div');\nel.className = 'lottie';")

    assert check(v1) == []


def test_every_registry_exposed_global_is_usable_when_declared() -> None:
    rules = load_library_rules()
    for rule in rules.rules.values():
        if not rule.exposed_globals or rule.name == "gsap":
            continue
        name = sorted(rule.exposed_globals)[0]
        builder = f"const library = {name};\nctx.timeline.set(ctx.root, {{ opacity: 1 }}, 0);"
        assert check(v2(builder, rule.name)) == [], rule.name
        assert found(check(v2(builder))) == {(StaticFindingCode.LIBRARY_UNDECLARED, name)}, rule.name
