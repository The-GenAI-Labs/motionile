from typing import Any

from tests.library_support import fixture_catalog, fixture_rules

from motionile.engine.ai.scenes.models import SceneModule, SceneModuleV2, StaticFinding, StaticFindingCode
from motionile.engine.ai.scenes.static_checks import check_scene_module, runtime_asset_ids

THREE_SCENE = (
    "const three = ctx.three({ position: [0, 0, 4] }, (t, api) => {\n"
    "  api.scene.rotation.y = t / 1000;\n"
    "});\n"
    "const phone = three.gltf('device-phone');\n"
    'const grid = three.texture("texture-grid");\n'
    "three.scene.add(phone.scene);\n"
)


def v2(builder: str, *, libraries: list[str] | None = None, scene_id: str = "intro") -> SceneModuleV2:
    return SceneModuleV2.model_validate(
        {"version": 2, "sceneId": scene_id, "builder": builder, "libraries": libraries or ["three"]}
    )


def check(module: SceneModule | SceneModuleV2, **options: Any) -> list[StaticFinding]:
    return check_scene_module(module, registry=fixture_rules(), components=fixture_catalog(), **options)


def asset_findings(findings: list[StaticFinding]) -> set[tuple[StaticFindingCode, str | None]]:
    asset_codes = {StaticFindingCode.ASSET_UNKNOWN, StaticFindingCode.ASSET_REFERENCE}
    return {(finding.code, finding.detail) for finding in findings if finding.code in asset_codes}


def test_three_loader_literals_are_runtime_asset_ids() -> None:
    assert runtime_asset_ids([v2(THREE_SCENE)], components=fixture_catalog()) == ("device-phone", "texture-grid")


def test_runtime_asset_ids_keep_document_order_across_lottie_and_three() -> None:
    builder = (
        "ctx.lottie('icon-check');\n"
        "const view = ctx.three();\n"
        "view.gltf('device-laptop');\n"
        "ctx.lottie('icon-check');\n"
        "(ctx.three()).texture('env-studio');\n"
    )

    assert runtime_asset_ids([v2(builder, libraries=["three", "lottie"])], components=fixture_catalog()) == (
        "icon-check",
        "device-laptop",
        "env-studio",
    )


def test_destructured_and_renamed_loaders_are_collected() -> None:
    builder = (
        "const { gltf, texture: loadTexture, scene } = ctx.three();\n"
        "gltf('shape-capsule');\n"
        "loadTexture('texture-grid');\n"
        "let later;\n"
        "later = ctx.three();\n"
        "later.gltf('prop-lightbulb');\n"
    )

    assert runtime_asset_ids([v2(builder)], components=fixture_catalog()) == (
        "shape-capsule",
        "texture-grid",
        "prop-lightbulb",
    )


def test_calls_on_other_objects_are_not_runtime_assets() -> None:
    builder = (
        "const loader = { gltf: (name) => name, texture: (name) => name };\n"
        "loader.gltf('not-an-asset');\n"
        "loader.texture('also-not');\n"
        "const three = ctx.three();\n"
        "three.scene.add(new three.THREE.Group());\n"
    )

    assert runtime_asset_ids([v2(builder)], components=fixture_catalog()) == ()
    assert asset_findings(check(v2(builder), runtime_assets={"device-phone"})) == set()


def test_unknown_three_assets_are_asset_unknown_findings() -> None:
    findings = check(v2(THREE_SCENE), runtime_assets={"device-phone"})

    assert asset_findings(findings) == {(StaticFindingCode.ASSET_UNKNOWN, "texture-grid")}


def test_known_three_assets_pass_and_no_catalog_skips_the_lookup() -> None:
    assert asset_findings(check(v2(THREE_SCENE), runtime_assets={"device-phone", "texture-grid"})) == set()
    assert asset_findings(check(v2(THREE_SCENE))) == set()


def test_three_loaders_take_the_asset_id_as_a_literal() -> None:
    builder = (
        "const three = ctx.three();\n"
        "const name = 'device-phone';\n"
        "three.gltf(name);\n"
        "three.texture(`texture-${name}`);\n"
    )

    assert asset_findings(check(v2(builder), runtime_assets={"device-phone"})) == {
        (StaticFindingCode.ASSET_REFERENCE, "gltf"),
        (StaticFindingCode.ASSET_REFERENCE, "texture"),
    }


def test_v1_modules_get_no_three_asset_findings() -> None:
    module = SceneModule(scene_id="intro", builder="const three = ctx.three();\nthree.gltf(1);")

    assert asset_findings(check(module, runtime_assets=set())) == set()
