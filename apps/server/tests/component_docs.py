import json
from pathlib import Path
from typing import Any, cast

from tests.component_goldens import ALL_ASPECTS, COMPONENT_GOLDENS, load_component_golden

from motionile.engine.render.runtime.components import ComponentSpec, load_component_catalog

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DOCS_PATH = REPOSITORY_ROOT / "docs" / "render-components.md"
GROUP_TITLES = {
    "text": "Text",
    "layout": "Layout",
    "data": "Data",
    "tech": "Tech",
    "math": "Math",
    "media": "Media",
    "three-d": "3D",
    "style": "Style",
}
DEFINITION_NAMES = {
    "wordRef": "word reference",
    "region": "region",
    "format": "number format",
    "point": "point",
    "panel": "panel",
    "range": "range",
}
FIRST_GROUP_HEADING = "## Text"


def type_of(schema: dict[str, Any]) -> str:
    reference = schema.get("$ref")
    if isinstance(reference, str):
        return DEFINITION_NAMES.get(reference.rsplit("/", 1)[-1], reference.rsplit("/", 1)[-1])
    if "enum" in schema:
        return "one of " + ", ".join(f"`{value}`" for value in cast("list[Any]", schema["enum"]))
    kinds = schema.get("type")
    if kinds == "array":
        return f"list of {type_of(cast('dict[str, Any]', schema['items']))}"
    if kinds == "object":
        names = ", ".join(f"`{name}`" for name in cast("dict[str, Any]", schema.get("properties", {})))
        return f"object ({names})"
    return str(kinds)


def constraints_of(schema: dict[str, Any]) -> str:
    parts: list[str] = []
    if "minimum" in schema or "maximum" in schema:
        parts.append(f"{schema.get('minimum', '')} to {schema.get('maximum', '')}")
    if "maxLength" in schema:
        parts.append(f"{schema.get('minLength', 0)} to {schema['maxLength']} characters")
    if "maxItems" in schema:
        parts.append(f"{schema.get('minItems', 0)} to {schema['maxItems']} items")
    if "pattern" in schema:
        parts.append(f"`{schema['pattern']}`")
    if schema.get("uniqueItems") is True:
        parts.append("unique")
    return "; ".join(parts)


def escape(text: str) -> str:
    return text.replace("|", "\\|")


def props_table(spec: ComponentSpec) -> list[str]:
    schema = cast("dict[str, Any]", spec.schema)
    required = set(cast("list[str]", schema.get("required", [])))
    rows = ["| Prop | Type | Required | Bounds | Description |", "| --- | --- | --- | --- | --- |"]
    for name, prop in cast("dict[str, dict[str, Any]]", schema["properties"]).items():
        description = str(prop.get("description", ""))
        if name in spec.composed_props:
            description = f"Written by the composer. {description}"
        rows.append(
            f"| `{name}` | {escape(type_of(prop))} | {'yes' if name in required else 'no'} | "
            f"{escape(constraints_of(prop))} | {escape(description)} |"
        )
    return rows


def golden_of(name: str) -> str:
    for group in COMPONENT_GOLDENS:
        golden = load_component_golden(group)
        for module in golden.modules:
            if any(component.name == name for component in module.components):
                return f"{group}/{module.scene_id}"
    return ""


def component_section(spec: ComponentSpec) -> list[str]:
    libraries = ", ".join(f"`{name}`" for name in spec.libraries) or "none (GSAP only)"
    golden = golden_of(spec.name)
    group, scene = golden.split("/") if golden else ("", "")
    previews = ", ".join(
        f"`apps/server/test-results/render-components/{group}/{aspect.replace(':', 'x')}-{scene}.png`"
        for aspect in ALL_ASPECTS
    )
    lines = [
        f"### `{spec.name}`",
        "",
        spec.description,
        "",
        f"- Libraries: {libraries}",
        f"- Render-cost weight: {spec.render_cost_weight}",
    ]
    if spec.asset_props:
        lines.append(f"- Curated asset props: {', '.join(f'`{name}`' for name in spec.asset_props)}")
    if spec.composed_props:
        lines.append(f"- Composer props: {', '.join(f'`{name}`' for name in spec.composed_props)}")
    if golden:
        lines.append(f"- Golden: `tests/fixtures/compositions/v1_2/components/{group}/`, scene `{scene}`")
        lines.append(f"- Rendered examples: {previews}")
    lines.extend(["", *props_table(spec), ""])
    for example in spec.examples:
        lines.extend(["```json", json.dumps(example, ensure_ascii=False), "```", ""])
    return lines


def component_docs(current: str) -> str:
    catalog = load_component_catalog()
    intro = current.split(f"\n{FIRST_GROUP_HEADING}\n", 1)[0]
    lines = [intro.rstrip("\n"), ""]
    for group, title in GROUP_TITLES.items():
        specs = [spec for name in catalog.names() if (spec := catalog.components[name]).group == group]
        lines.extend([f"## {title}", ""])
        for spec in specs:
            lines.extend(component_section(spec))
    return "\n".join(lines).rstrip("\n") + "\n"


def write_component_docs() -> Path:
    DOCS_PATH.write_text(component_docs(DOCS_PATH.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    return DOCS_PATH
