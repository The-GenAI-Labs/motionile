import json
from collections.abc import Callable, Iterable, Mapping
from typing import Final, cast

from pydantic import JsonValue

from motionile.engine.render.library_rules import ALWAYS_LOADED, LibraryRule, LibraryRules
from motionile.engine.render.runtime.components import ComponentCatalog, ComponentSpec

LIBRARIES_PLACEHOLDER: Final = "@runtime-libraries"
COMPONENTS_PLACEHOLDER: Final = "@runtime-components"
NONE_TEXT: Final = "none"
MAX_ENUM_VALUES: Final = 8
MAX_DESCRIPTION_CHARS: Final = 240
MAX_PATTERN_CHARS: Final = 40
MAX_EXAMPLE_CHARS: Final = 480
HELPERS: Final[Mapping[str, str]] = {
    "gsap": "`ctx.timeline`",
    "three": "`ctx.three`",
    "pixi": "`ctx.pixi`",
    "canvas2d": "`ctx.canvas`",
    "lottie": "`ctx.lottie`",
    "anime": "`ctx.anime`",
    "katex": "`ctx.katex`",
    "rough": "`ctx.rough`",
    "noise": "`ctx.noise`",
    "d3": "`ctx.library`",
}
LIBRARY_HEADER: Final = (
    "| Library | Version | Global in the builder | Helper | Weight | Banned members |",
    "| ------- | ------- | --------------------- | ------ | ------ | -------------- |",
)

type Schema = Mapping[str, JsonValue]


class RuntimeTablesError(Exception):
    pass


def ascii_text(text: str) -> str:
    folded = text.encode("ascii", "ignore").decode("ascii")
    return " ".join(folded.split())


def code_list(names: Iterable[str]) -> str:
    listed = [f"`{name}`" for name in sorted(names)]
    return ", ".join(listed) if listed else NONE_TEXT


def library_row(rule: LibraryRule) -> str:
    banned = code_list(rule.banned_apis)
    if rule.name in ALWAYS_LOADED:
        banned = f"always loaded; {banned}"
    cells = [
        f"`{rule.name}`",
        rule.version,
        code_list(rule.exposed_globals),
        HELPERS.get(rule.name, NONE_TEXT),
        str(rule.weight),
        banned,
    ]
    return f"| {' | '.join(cells)} |"


def library_table(rules: LibraryRules) -> str:
    ordered = rules.ordered(rules.names())
    return "\n".join([*LIBRARY_HEADER, *(library_row(rule) for rule in ordered)])


def as_schema(value: JsonValue) -> Schema:
    return cast("Schema", value) if isinstance(value, dict) else {}


def resolved(schema: Schema, root: Schema) -> Schema:
    reference = schema.get("$ref")
    if not isinstance(reference, str) or not reference.startswith("#/$defs/"):
        return schema
    definitions = as_schema(root.get("$defs", {}))
    return as_schema(definitions.get(reference.removeprefix("#/$defs/"), {}))


def bounds_text(schema: Schema, low_key: str, high_key: str) -> str:
    low = schema.get(low_key)
    high = schema.get(high_key)
    if low is not None and high is not None:
        return f" {low}..{high}"
    if low is not None:
        return f" >= {low}"
    if high is not None:
        return f" <= {high}"
    return ""


def enum_text(values: list[JsonValue]) -> str:
    shown = "|".join(str(value) for value in values[:MAX_ENUM_VALUES])
    return f"one of {shown}" + ("|..." if len(values) > MAX_ENUM_VALUES else "")


def type_name(schema: Schema) -> str:
    kind = schema.get("type")
    if isinstance(kind, list):
        return " or ".join(str(item) for item in kind)
    return str(kind) if isinstance(kind, str) else "value"


def string_label(target: Schema, root: Schema, depth: int) -> str:
    del root, depth
    pattern = target.get("pattern")
    suffix = f" matching `{pattern}`" if isinstance(pattern, str) and len(pattern) <= MAX_PATTERN_CHARS else ""
    return "string" + bounds_text(target, "minLength", "maxLength") + suffix


def number_label(target: Schema, root: Schema, depth: int) -> str:
    del root, depth
    return type_name(target) + bounds_text(target, "minimum", "maximum")


def array_label(target: Schema, root: Schema, depth: int) -> str:
    items = as_schema(target.get("items", {}))
    inner = type_label(items, root, depth + 1) if depth < 1 else type_name(resolved(items, root))
    return f"array of {inner}" + bounds_text(target, "minItems", "maxItems")


def object_label(target: Schema, root: Schema, depth: int) -> str:
    del root, depth
    keys = sorted(as_schema(target.get("properties", {})))
    return f"object {{{', '.join(keys)}}}" if keys else "object"


TYPE_LABELS: Final[Mapping[str, Callable[[Schema, Schema, int], str]]] = {
    "string": string_label,
    "number": number_label,
    "integer": number_label,
    "array": array_label,
    "object": object_label,
}


def type_label(schema: Schema, root: Schema, depth: int = 0) -> str:
    target = resolved(schema, root)
    choices = target.get("anyOf") or target.get("oneOf")
    enum = target.get("enum")
    if isinstance(choices, list):
        label = " or ".join(type_label(as_schema(choice), root, depth) for choice in choices)
    elif isinstance(enum, list):
        label = enum_text(enum)
    elif "const" in target:
        label = f"exactly {target['const']}"
    else:
        render = TYPE_LABELS.get(type_name(target))
        label = render(target, root, depth) if render is not None else type_name(target)
    return label


def props_text(spec: ComponentSpec) -> str:
    root: Schema = spec.schema
    properties = as_schema(root.get("properties", {}))
    required_raw = root.get("required", [])
    required = {str(name) for name in required_raw} if isinstance(required_raw, list) else set[str]()
    parts: list[str] = []
    for name in sorted(properties, key=lambda key: (key not in required, key)):
        if name in spec.composed_props:
            continue
        marker = "" if name in required else "?"
        parts.append(f"`{name}`{marker} {type_label(as_schema(properties[name]), root)}")
    return "; ".join(parts) if parts else NONE_TEXT


def component_line(spec: ComponentSpec) -> str:
    libraries = code_list(spec.libraries)
    description = ascii_text(spec.description)[:MAX_DESCRIPTION_CHARS]
    still = " Intentionally still." if spec.static else ""
    assets = f" Asset props: {code_list(spec.asset_props)}." if spec.asset_props else ""
    return (
        f"- `{spec.name}` ({spec.group}; libraries {libraries}; weight {spec.render_cost_weight}): "
        f"{description}{still}{assets} Props (? = optional): {ascii_text(props_text(spec))}.{example_text(spec)}"
    )


def example_text(spec: ComponentSpec) -> str:
    for example in spec.examples:
        text = json.dumps(example, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
        if len(text) <= MAX_EXAMPLE_CHARS and "`" not in text:
            return f" Example props: `{text}`"
    return ""


def component_list(catalog: ComponentCatalog) -> str:
    specs = [spec for name in catalog.names() if (spec := catalog.get(name)) is not None]
    if not specs:
        return "No components are available in this release: use the library helpers and GSAP."
    groups = sorted({spec.group for spec in specs})
    ordered = sorted(specs, key=lambda spec: (groups.index(spec.group), spec.name))
    return "\n".join(component_line(spec) for spec in ordered)


def render_runtime_tables(text: str, rules: LibraryRules, catalog: ComponentCatalog) -> str:
    lines = text.split("\n")
    if lines.count(LIBRARIES_PLACEHOLDER) != 1 or lines.count(COMPONENTS_PLACEHOLDER) != 1:
        raise RuntimeTablesError("the runtime@1.2 reference must hold each table placeholder exactly once")
    replacements = {LIBRARIES_PLACEHOLDER: library_table(rules), COMPONENTS_PLACEHOLDER: component_list(catalog)}
    return "\n".join(replacements.get(line, line) for line in lines)
