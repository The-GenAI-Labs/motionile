import base64
import json
import re
from importlib import resources
from typing import Any

import pytest

from motionile.engine.ai.scenes.models import COMPONENT_ID_PATTERN
from motionile.engine.render.models import (
    Aspect,
    NondeterministicLoopError,
    RenderLimits,
    SceneTooHeavyError,
)
from motionile.engine.render.runtime.components import COMPONENT_NAME_PATTERN
from motionile.engine.render.runtime.libraries import LIBRARY_NAMES, read_library_manifests
from motionile.engine.render.sandbox import (
    AdapterInfo,
    ComponentInfo,
    HeavyScene,
    LoopViolation,
    PageSpec,
    RuntimeAssetPayload,
    RuntimeState,
    init_script_source,
    load_browser_script,
    parse_composition_info,
    seek_state,
)
from motionile.engine.render.synthetic import SyntheticScene, build_synthetic_narration

NARRATION = build_synthetic_narration([SyntheticScene("main", "hello world")])
LIBRARY_ENTRY = re.compile(
    r"^    (?P<name>\w+): Object\.freeze\(\{ "
    r'global: (?:null|"(?P<global>\w+)"), exposed: (?P<exposed>true|false) \}\),$',
    re.MULTILINE,
)
LEGACY_SEEK = (
    'if (typeof seekMedia === "function") {\n'
    "      return Promise.resolve(seekMedia(timeMs)).then(() => violations.length);"
)


def runtime_source() -> str:
    return (
        resources.files("motionile.engine.render.runtime").joinpath("v1_2", "motionile.js").read_text(encoding="utf-8")
    )


def script_config(script: str) -> dict[str, Any]:
    header = script.split("\n", 1)[0]
    return json.loads(header.removeprefix("window.__motionileConfig = ").removesuffix(";"))


def v1_2_payload(**composition: Any) -> dict[str, Any]:
    return {
        "composition": {
            "durationMs": 2000,
            "runtime": "1.2",
            "aspects": ["16:9"],
            "scenes": [{"id": "main", "startMs": 0, "endMs": 2000, "contentEndMs": 1500}],
            "media": {"unknown": [], "sequences": 0},
            **composition,
        },
        "timelineDurationMs": 2000,
        "sceneElements": ["main"],
    }


def test_the_runtime_library_table_matches_the_registry_manifests() -> None:
    table = {
        match["name"]: (match["global"], match["exposed"] == "true")
        for match in LIBRARY_ENTRY.finditer(runtime_source())
    }

    assert set(table) == set(LIBRARY_NAMES)
    for manifest in read_library_manifests():
        global_name, exposed = table[manifest.name]
        if global_name is None:
            assert manifest.global_names == []
        else:
            assert global_name in manifest.global_names
        assert exposed == (global_name in manifest.exposed_globals)


def test_the_runtime_reads_every_injected_limit() -> None:
    source = runtime_source()

    for key in RenderLimits().window_payload():
        assert f'read("{key}")' in source


def test_the_runtime_checks_component_uses_with_the_server_patterns() -> None:
    source = runtime_source()

    assert f"const COMPONENT_ID = /{COMPONENT_ID_PATTERN}/;" in source
    assert f"const COMPONENT_NAME = /{COMPONENT_NAME_PATTERN}/;" in source


def test_the_runtime_is_version_one_two_and_defines_the_adapter_hook() -> None:
    source = runtime_source()

    assert 'const RUNTIME = "1.2";' in source
    assert '["__mo_seekAdapters", seekAdapters]' in source
    assert source.index("installTraps();") < source.index('Object.defineProperty(window, "Motionile"')


def test_the_sandbox_only_calls_the_adapter_hook_when_a_page_defines_it() -> None:
    source = load_browser_script("sandbox_init.js")

    assert 'if (typeof seekAdapters === "function") {' in source
    assert LEGACY_SEEK in source
    assert 'removeInterface(window, "OffscreenCanvas", "OffscreenCanvas");' in source


def test_limits_and_runtime_assets_reach_the_page_configuration() -> None:
    lottie = RuntimeAssetPayload("lottie", "application/json", b'{"v":"5.7.0"}')
    model = RuntimeAssetPayload("gltf", "model/gltf-binary", b"glTF\x02\x00")
    spec = PageSpec(
        html="<html></html>",
        narration=NARRATION,
        aspect=Aspect.LANDSCAPE,
        seed=7,
        runtime_assets={"robot": model, "icon": lottie},
    )

    config = script_config(init_script_source(spec, RenderLimits(max_draw_calls=12)))

    assert config["limits"] == {
        "maxDrawCalls": 12,
        "maxTriangles": 1_500_000,
        "maxTextureBytes": 268_435_456,
        "maxPixiObjects": 20_000,
    }
    assert list(config["runtimeAssets"]) == ["icon", "robot"]
    assert config["runtimeAssets"]["icon"] == {
        "kind": "lottie",
        "contentType": "application/json",
        "text": '{"v":"5.7.0"}',
    }
    assert config["runtimeAssets"]["robot"] == {
        "kind": "gltf",
        "contentType": "model/gltf-binary",
        "base64": base64.b64encode(b"glTF\x02\x00").decode("ascii"),
    }


def test_a_page_without_runtime_assets_or_limits_gets_neither() -> None:
    spec = PageSpec(html="<html></html>", narration=NARRATION, aspect=Aspect.LANDSCAPE, seed=7)

    config = script_config(init_script_source(spec))

    assert "limits" not in config
    assert "runtimeAssets" not in config


def test_composition_info_reads_the_v1_2_summaries() -> None:
    parsed = parse_composition_info(
        v1_2_payload(
            libraries=["canvas2d", "three"],
            adapters=[
                {"scene": "main", "name": "three", "kind": "three", "canvas": True},
                {"scene": "main", "name": "ticker", "kind": "custom", "canvas": False},
            ],
            components=[{"scene": "main", "id": "chart", "name": "barChart"}],
            loopViolations=[{"api": "requestAnimationFrame", "phase": "build", "scene": "main", "adapter": None}],
            heavy={"scene": "main", "metric": "drawCalls", "value": 401, "limit": 400},
            trapped={"load": 1, "library": 0},
        )
    )

    assert parsed.libraries == ("canvas2d", "three")
    assert parsed.adapters == (
        AdapterInfo("main", "three", "three", canvas=True),
        AdapterInfo("main", "ticker", "custom", canvas=False),
    )
    assert parsed.components == (ComponentInfo("main", "chart", "barChart"),)
    assert parsed.state == RuntimeState(
        loop_violations=(LoopViolation("requestAnimationFrame", "build", "main"),),
        heavy=HeavyScene("main", "drawCalls", 401, 400),
    )


def test_a_v1_1_composition_has_an_empty_runtime_state() -> None:
    payload = v1_2_payload(runtime="1.1")

    parsed = parse_composition_info(payload)

    assert parsed.libraries == ()
    assert parsed.adapters == ()
    assert parsed.components == ()
    assert parsed.state == RuntimeState()
    assert parsed.state.error() is None


def test_loop_violations_become_a_nondeterministic_loop_error() -> None:
    state = RuntimeState(
        loop_violations=(
            LoopViolation("setTimeout", "seek", "main", "ticker"),
            LoopViolation("requestAnimationFrame", "idle"),
        ),
        heavy=HeavyScene("main", "triangles", 2, 1),
    )

    error = state.error()

    assert isinstance(error, NondeterministicLoopError)
    assert error.code == "nondeterministic_loop"
    assert error.loops == (
        "setTimeout during seek in scene main through the ticker adapter",
        "requestAnimationFrame during idle",
    )


def test_a_heavy_scene_becomes_a_scene_too_heavy_error() -> None:
    error = RuntimeState(heavy=HeavyScene("main", "pixiObjects", 20_001, 20_000)).error()

    assert isinstance(error, SceneTooHeavyError)
    assert error.code == "scene_too_heavy"
    assert (error.scene, error.metric, error.value, error.limit) == ("main", "pixiObjects", 20_001, 20_000)


@pytest.mark.parametrize("result", [0, 3, None, {"violations": 0}, {"violations": 0, "runtime": None}])
def test_a_seek_without_a_runtime_report_has_no_state(result: object) -> None:
    assert seek_state(result) is None


def test_a_seek_report_carries_the_runtime_state() -> None:
    state = seek_state(
        {
            "violations": 0,
            "runtime": {
                "loopViolations": [{"api": "setInterval", "phase": "seek", "scene": "main", "adapter": "pixi"}],
                "heavy": None,
            },
        }
    )

    assert state == RuntimeState(loop_violations=(LoopViolation("setInterval", "seek", "main", "pixi"),))
