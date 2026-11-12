import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import JsonValue
from tests.component_docs import DOCS_PATH

from motionile.engine.ai.scenes.composer import composed_props
from motionile.engine.ai.scenes.highlight import FAMILY_NAMES, LANGUAGE_LEXERS
from motionile.engine.ai.scenes.models import ComponentUse, SceneModuleV2
from motionile.engine.ai.scenes.static_checks import check_scene_module
from motionile.engine.render.runtime.component_props import prop_problems
from motionile.engine.render.runtime.components import (
    COMPONENTS_DIRECTORY,
    ComponentSpec,
    load_component_catalog,
)
from motionile.engine.render.runtime.libraries import LIBRARY_NAMES

RUNTIME = Path(__file__).resolve().parents[4] / "src" / "motionile" / "engine" / "render" / "runtime"
V1_2 = RUNTIME / "v1_2"
COMPONENTS = V1_2 / COMPONENTS_DIRECTORY
DRAFT = "https://json-schema.org/draft/2020-12/schema"
ASSET_ID_PATTERN = "^[a-z0-9-]{1,64}$"
SPEC_GROUPS: dict[str, tuple[str, ...]] = {
    "text": ("kineticText", "typewriter", "highlightWords", "quote"),
    "layout": ("titleCard", "lowerThird", "splitScreen", "grid", "callout", "endCard"),
    "data": ("barChart", "lineChart", "donutChart", "counter", "table", "timeline"),
    "tech": ("codeBlock", "terminal", "flowDiagram", "architectureDiagram", "sequenceDiagram"),
    "math": ("equation", "graphPlot"),
    "media": ("imageFrame", "sequencePlayer", "lottieIcon"),
    "three-d": ("deviceMockup3D", "globe3D", "text3D", "particles3D", "isometricStack"),
    "style": ("sketchify",),
}
FORBIDDEN_SCRIPT_PATTERNS = {
    "innerHTML": r"\binnerHTML\b",
    "outerHTML": r"\bouterHTML\b",
    "insertAdjacentHTML": r"\binsertAdjacentHTML\b",
    "document.write": r"\bdocument\.write",
    "eval": r"\beval\s*\(",
    "Function constructor": r"\bnew\s+Function\b",
    "timers": r"\b(setTimeout|setInterval|requestAnimationFrame|requestIdleCallback)\b",
    "clock": r"\b(Date|performance)\b",
    "unseeded random": r"\bMath\.random\b",
    "network": r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|importScripts)\b",
    "workers": r"\b(Worker|SharedWorker|OffscreenCanvas|transferControlToOffscreen)\b",
    "storage": r"\b(localStorage|sessionStorage|indexedDB)\b",
    "library globals": r"\bwindow\.(THREE|PIXI|d3|katex|rough|lottie|anime|MotionileNoise)\b",
}
REGISTRATION = re.compile(r"Object\.assign\(components, \{([^}]*)\}\);")
WEBGL_WEIGHT = 2


def catalog_document() -> dict[str, Any]:
    return cast("dict[str, Any]", json.loads((COMPONENTS / "catalog.json").read_text(encoding="utf-8")))


def schema_of(name: str) -> dict[str, Any]:
    return cast("dict[str, Any]", json.loads((COMPONENTS / "schemas" / f"{name}.json").read_text(encoding="utf-8")))


def spec_of(name: str) -> ComponentSpec:
    spec = load_component_catalog().get(name)
    assert spec is not None
    return spec


def script_of(group: str) -> str:
    return (COMPONENTS / f"{group}.js").read_text(encoding="utf-8")


def registered_names(group: str) -> list[str]:
    found = REGISTRATION.findall(script_of(group))
    assert len(found) == 1, f"{group}.js must register its components in one Object.assign call"
    return [entry.split(":")[0].strip() for entry in found[0].split(",") if entry.strip()]


def all_names() -> list[str]:
    return [name for names in SPEC_GROUPS.values() for name in names]


def walk(schema: dict[str, Any], path: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
    yield path, schema
    for key in ("anyOf", "oneOf"):
        for index, option in enumerate(cast("list[dict[str, Any]]", schema.get(key, []))):
            yield from walk(option, f"{path}/{key}/{index}")
    for name, child in cast("dict[str, dict[str, Any]]", schema.get("properties", {})).items():
        yield from walk(child, f"{path}/{name}")
    if isinstance(schema.get("items"), dict):
        yield from walk(cast("dict[str, Any]", schema["items"]), f"{path}/items")
    for name, child in cast("dict[str, dict[str, Any]]", schema.get("$defs", {})).items():
        yield from walk(child, f"{path}/$defs/{name}")


def bounding_problems(path: str, node: dict[str, Any]) -> list[str]:
    kinds = node.get("type")
    names = [kinds] if isinstance(kinds, str) else cast("list[str]", kinds or [])
    problems: list[str] = []
    if "object" in names and node.get("additionalProperties") is not False:
        problems.append(f"{path} is an open object")
    if "string" in names and "maxLength" not in node and "enum" not in node:
        problems.append(f"{path} is an unbounded string")
    if ("number" in names or "integer" in names) and ("minimum" not in node or "maximum" not in node):
        problems.append(f"{path} is an unbounded number")
    if "array" in names and "maxItems" not in node:
        problems.append(f"{path} is an unbounded array")
    return problems


def test_the_catalog_lists_exactly_the_components_of_the_spec() -> None:
    catalog = load_component_catalog()

    assert sorted(catalog.names()) == sorted(all_names())
    for group, names in SPEC_GROUPS.items():
        for name in names:
            spec = spec_of(name)
            assert spec.group == group
            assert spec.script == f"{COMPONENTS_DIRECTORY}/{group}.js"


def test_every_group_script_registers_exactly_its_components() -> None:
    for group, names in SPEC_GROUPS.items():
        assert sorted(registered_names(group)) == sorted(names)
    assert sorted(path.stem for path in COMPONENTS.glob("*.js")) == sorted(SPEC_GROUPS)


@pytest.mark.parametrize("group", list(SPEC_GROUPS))
def test_component_scripts_never_reach_unsafe_or_nondeterministic_apis(group: str) -> None:
    source = script_of(group)

    found = [label for label, pattern in FORBIDDEN_SCRIPT_PATTERNS.items() if re.search(pattern, source)]

    assert found == []
    assert source.startswith('(() => {\n  "use strict";')
    assert "textContent" in source


@pytest.mark.parametrize("name", all_names())
def test_every_schema_is_a_closed_bounded_draft_2020_12_object(name: str) -> None:
    schema = schema_of(name)

    problems = [problem for path, node in walk(schema) for problem in bounding_problems(path or "props", node)]

    assert schema["$schema"] == DRAFT
    assert schema["title"] == name
    assert schema["type"] == "object"
    assert problems == []


def test_the_schema_directory_holds_one_schema_per_component() -> None:
    assert sorted(path.stem for path in (COMPONENTS / "schemas").glob("*.json")) == sorted(all_names())


def test_shared_definitions_are_identical_in_every_schema() -> None:
    seen: dict[str, Any] = {}
    for name in all_names():
        for key, definition in cast("dict[str, Any]", schema_of(name).get("$defs", {})).items():
            seen.setdefault(key, definition)
            assert definition == seen[key], f"$defs.{key} of {name} differs from the other schemas"
    assert {"wordRef", "region"} <= set(seen)


@pytest.mark.parametrize("name", all_names())
def test_every_prop_in_a_schema_is_read_by_its_component(name: str) -> None:
    source = script_of(spec_of(name).group)

    unread = [prop for prop in schema_of(name)["properties"] if not re.search(rf"\bprops\??\.{prop}\b", source)]

    assert unread == []


def test_libraries_and_asset_props_follow_the_registry() -> None:
    for name in all_names():
        spec = spec_of(name)
        properties = cast("dict[str, dict[str, Any]]", schema_of(name)["properties"])
        assert set(spec.libraries) <= set(LIBRARY_NAMES)
        for prop in spec.asset_props:
            assert properties[prop]["pattern"] == ASSET_ID_PATTERN
        if "three" in spec.libraries:
            assert spec.render_cost_weight >= WEBGL_WEIGHT
        else:
            assert spec.render_cost_weight == 1
    assert spec_of("lottieIcon").asset_props == ("asset",)
    assert spec_of("deviceMockup3D").asset_props == ("model", "environment")
    assert spec_of("globe3D").asset_props == ("texture",)


@pytest.mark.parametrize("name", all_names())
def test_every_catalog_example_passes_the_scene_static_checks(name: str) -> None:
    spec = spec_of(name)
    assert spec.examples
    for example in spec.examples:
        module = SceneModuleV2.model_validate(
            {
                "sceneId": "example",
                "builder": 'ctx.use("example");',
                "libraries": list(spec.libraries),
                "components": [{"id": "example", "name": name, "props": dict(example)}],
            }
        )

        assert check_scene_module(module) == []


def test_code_block_languages_and_token_families_follow_the_highlighter() -> None:
    properties = cast("dict[str, Any]", schema_of("codeBlock")["properties"])
    token = properties["highlighted"]["items"]["items"]["properties"]["c"]
    css = (V1_2 / "base.css").read_text(encoding="utf-8")

    assert sorted(properties["language"]["enum"]) == sorted(LANGUAGE_LEXERS)
    assert sorted(token["enum"]) == sorted(FAMILY_NAMES)
    assert spec_of("codeBlock").composed_props == ("highlighted",)
    assert [family for family in sorted(FAMILY_NAMES) if f".mo-tok-{family}" not in css] == []


def test_the_composed_code_block_props_fit_the_schema() -> None:
    example = dict(spec_of("codeBlock").examples[0])

    composed = composed_props(ComponentUse(id="code", name="codeBlock", props=example))

    assert prop_problems(cast("JsonValue", composed), spec_of("codeBlock").schema) == []
    assert composed["highlighted"]


def test_the_end_card_template_delegates_only_to_the_component() -> None:
    runtime = (V1_2 / "motionile.js").read_text(encoding="utf-8")
    layout = script_of("layout")

    assert "needs the endCard component script" in runtime
    assert "mo-end-card" not in runtime
    assert all(name in layout for name in ("mo-end-card-cta", "mo-end-card-handle", "mo-end-card-credits"))


def test_the_v1_2_manifest_serves_every_component_script_and_the_catalog() -> None:
    manifest = cast("dict[str, Any]", json.loads((V1_2 / "manifest.json").read_text(encoding="utf-8")))
    served = {cast("str", entry["path"]) for entry in cast("list[dict[str, Any]]", manifest["files"])}

    assert {f"{COMPONENTS_DIRECTORY}/{group}.js" for group in SPEC_GROUPS} <= served
    assert f"{COMPONENTS_DIRECTORY}/catalog.json" in served
    assert not any(path.startswith(f"{COMPONENTS_DIRECTORY}/schemas/") for path in served)
    assert catalog_document()["version"] == 1


def test_the_component_docs_describe_every_component_and_prop() -> None:
    text = DOCS_PATH.read_text(encoding="utf-8")

    for name in all_names():
        heading = f"### `{name}`"
        assert heading in text
        section = text.split(heading, 1)[1].split("\n### ", 1)[0]
        missing = [prop for prop in schema_of(name)["properties"] if f"| `{prop}`" not in section]
        assert missing == [], f"docs/render-components.md is out of date for {name}"
