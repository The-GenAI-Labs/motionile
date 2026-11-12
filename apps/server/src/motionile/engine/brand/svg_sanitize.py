import hashlib
import math
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Final
from xml.etree.ElementTree import Element, ParseError

import tinycss2
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
from tinycss2.ast import Declaration, Node, QualifiedRule

SVG_NAMESPACE: Final = "http://www.w3.org/2000/svg"
XLINK_NAMESPACE: Final = "http://www.w3.org/1999/xlink"
MAX_SVG_BYTES: Final = 512 * 1024
MAX_DEPTH: Final = 32
MAX_ELEMENTS: Final = 5_000
MAX_ATTRIBUTE_CHARS: Final = 64 * 1024
MAX_PATH_CHARS: Final = 256 * 1024
MAX_FILTER_PRIMITIVES: Final = 32
MAX_DIMENSION: Final = 100_000.0
GZIP_MAGIC: Final = b"\x1f\x8b"
UTF8_BOM: Final = b"\xef\xbb\xbf"
VIEW_BOX_PARTS: Final = 4

STRUCTURE_ELEMENTS: Final = frozenset({"svg", "g", "defs"})
SHAPE_ELEMENTS: Final = frozenset({"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"})
PAINT_ELEMENTS: Final = frozenset({"linearGradient", "radialGradient", "stop", "clipPath", "mask", "pattern"})
FILTER_PRIMITIVES: Final = frozenset(
    {
        "feGaussianBlur",
        "feOffset",
        "feFlood",
        "feComposite",
        "feMerge",
        "feMergeNode",
        "feColorMatrix",
        "feBlend",
        "feDropShadow",
    }
)
ALLOWED_ELEMENTS: Final = STRUCTURE_ELEMENTS | SHAPE_ELEMENTS | PAINT_ELEMENTS | FILTER_PRIMITIVES | {"filter"}
SCRIPT_ELEMENTS: Final = frozenset({"script", "handler", "listener"})
FOREIGN_ELEMENTS: Final = frozenset({"foreignObject", "iframe", "embed", "object"})
TEXT_ELEMENTS: Final = frozenset({"text", "tspan", "textPath"})
STYLE_ELEMENT: Final = "style"
REFERENCING_ELEMENTS: Final = frozenset({"linearGradient", "radialGradient", "pattern"})

NUMBER: Final = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
NUMBER_PATTERN: Final = re.compile(rf"^\s*{NUMBER}\s*$")
LENGTH_PATTERN: Final = re.compile(rf"^\s*({NUMBER})\s*(px|pt|em|ex|mm|cm|in|pc|%)?\s*$")
NUMBER_LIST_PATTERN: Final = re.compile(rf"^\s*(?:{NUMBER}(?:\s*,\s*|\s+)?)*\s*$")
PATH_DATA_PATTERN: Final = re.compile(r"^[MmLlHhVvCcSsQqTtAaZz0-9eE.,+\-\s]*$")
ID_PATTERN: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,127}$")
CLASS_PATTERN: Final = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,127}$")
CLASS_SELECTOR_PATTERN: Final = re.compile(r"^\.([A-Za-z_][A-Za-z0-9_-]{0,127})$")
SAFE_VALUE_PATTERN: Final = re.compile(r"^[A-Za-z0-9#.,%()\s+\-]*$")
FUNCTION_PATTERN: Final = re.compile(r"([A-Za-z-]+)\s*\(")
URL_PATTERN: Final = re.compile(r"url\s*\(\s*([^)]*?)\s*\)", re.IGNORECASE)
LOCAL_REFERENCE_PATTERN: Final = re.compile(r"^#([A-Za-z_][A-Za-z0-9_.-]{0,127})$")
PRESERVE_ASPECT_PATTERN: Final = re.compile(r"^\s*(none|x(Min|Mid|Max)Y(Min|Mid|Max))(\s+(meet|slice))?\s*$")
ENCODING_PATTERN: Final = re.compile(rb"^\s*<\?xml[^>]*\bencoding\s*=\s*[\"']([A-Za-z0-9._-]+)[\"']")
VALUE_FUNCTIONS: Final = frozenset(
    {"url", "rgb", "rgba", "hsl", "hsla", "matrix", "translate", "scale", "rotate", "skewx", "skewy"}
)
ALLOWED_ENCODINGS: Final = frozenset({"utf-8", "utf8", "us-ascii", "ascii"})

LENGTH_ATTRIBUTES: Final = frozenset(
    {"x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "width", "height", "fx", "fy", "fr"}
)
NUMBER_ATTRIBUTES: Final = frozenset(
    {
        "opacity",
        "fill-opacity",
        "stroke-opacity",
        "stop-opacity",
        "flood-opacity",
        "stroke-width",
        "stroke-miterlimit",
        "stroke-dashoffset",
        "offset",
        "dx",
        "dy",
        "k1",
        "k2",
        "k3",
        "k4",
        "pathLength",
    }
)
NUMBER_LIST_ATTRIBUTES: Final = frozenset({"points", "stdDeviation", "values", "stroke-dasharray"})
PAINT_ATTRIBUTES: Final = frozenset({"fill", "stroke", "stop-color", "flood-color", "color"})
REFERENCE_ATTRIBUTES: Final = frozenset({"clip-path", "mask", "filter"})
TRANSFORM_ATTRIBUTES: Final = frozenset({"transform", "gradientTransform", "patternTransform"})
UNITS: Final = frozenset({"userSpaceOnUse", "objectBoundingBox"})
ENUMERATED_ATTRIBUTES: Final[Mapping[str, frozenset[str]]] = {
    "fill-rule": frozenset({"nonzero", "evenodd"}),
    "clip-rule": frozenset({"nonzero", "evenodd"}),
    "gradientUnits": UNITS,
    "patternUnits": UNITS,
    "patternContentUnits": UNITS,
    "clipPathUnits": UNITS,
    "maskUnits": UNITS,
    "maskContentUnits": UNITS,
    "filterUnits": UNITS,
    "primitiveUnits": UNITS,
    "spreadMethod": frozenset({"pad", "reflect", "repeat"}),
    "stroke-linecap": frozenset({"butt", "round", "square"}),
    "stroke-linejoin": frozenset({"miter", "round", "bevel", "arcs", "miter-clip"}),
    "operator": frozenset({"over", "in", "out", "atop", "xor", "arithmetic"}),
    "mode": frozenset({"normal", "multiply", "screen", "darken", "lighten", "overlay"}),
    "type": frozenset({"matrix", "saturate", "hueRotate", "luminanceToAlpha"}),
    "color-interpolation-filters": frozenset({"auto", "sRGB", "linearRGB"}),
    "visibility": frozenset({"visible", "hidden", "collapse"}),
    "display": frozenset({"inline", "block", "none"}),
}
FILTER_INPUTS: Final = frozenset(
    {"SourceGraphic", "SourceAlpha", "BackgroundImage", "BackgroundAlpha", "FillPaint", "StrokePaint"}
)
STYLE_PROPERTIES: Final = (
    PAINT_ATTRIBUTES
    | REFERENCE_ATTRIBUTES
    | {
        "opacity",
        "fill-opacity",
        "stroke-opacity",
        "stop-opacity",
        "flood-opacity",
        "stroke-width",
        "stroke-miterlimit",
        "stroke-dashoffset",
        "stroke-dasharray",
        "fill-rule",
        "clip-rule",
        "stroke-linecap",
        "stroke-linejoin",
        "visibility",
        "display",
    }
)


class SvgUnsafeError(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class SanitizedSvg:
    markup: str
    width: float
    height: float
    sha256: str
    dropped_elements: int
    dropped_attributes: int


@dataclass(slots=True)
class CleanNode:
    tag: str
    attributes: dict[str, str]
    children: list["CleanNode"] = field(default_factory=list["CleanNode"])


@dataclass(slots=True)
class Walk:
    class_styles: dict[str, dict[str, str]]
    elements: int = 0
    path_chars: int = 0
    filter_primitives: int = 0
    dropped_elements: int = 0
    dropped_attributes: int = 0
    ids: set[str] = field(default_factory=set[str])


def local_name(tag: str) -> tuple[str | None, str]:
    if tag.startswith("{"):
        namespace, _, name = tag[1:].partition("}")
        return namespace, name
    return None, tag


def decode_source(data: bytes) -> bytes:
    if len(data) > MAX_SVG_BYTES:
        raise SvgUnsafeError("svg_too_large")
    if data.startswith(GZIP_MAGIC):
        raise SvgUnsafeError("svg_compressed")
    body = data.removeprefix(UTF8_BOM)
    try:
        body.decode("utf-8")
    except UnicodeDecodeError:
        raise SvgUnsafeError("svg_not_utf8") from None
    declared = ENCODING_PATTERN.match(body)
    if declared is not None and declared.group(1).decode("ascii").lower() not in ALLOWED_ENCODINGS:
        raise SvgUnsafeError("svg_not_utf8")
    return body


def parse_root(body: bytes) -> Element:
    try:
        root = fromstring(body, forbid_dtd=True)
    except DefusedXmlException:
        raise SvgUnsafeError("svg_dtd_forbidden") from None
    except ParseError:
        raise SvgUnsafeError("svg_malformed") from None
    if root.tag != f"{{{SVG_NAMESPACE}}}svg":
        raise SvgUnsafeError("svg_not_svg")
    return root


def is_safe_value(value: str) -> bool:
    if not SAFE_VALUE_PATTERN.match(value):
        return False
    if any(name.lower() not in VALUE_FUNCTIONS for name in FUNCTION_PATTERN.findall(value)):
        return False
    return all(LOCAL_REFERENCE_PATTERN.match(target) for target in URL_PATTERN.findall(value))


def is_transform(value: str) -> bool:
    names = [name.lower() for name in FUNCTION_PATTERN.findall(value)]
    return bool(SAFE_VALUE_PATTERN.match(value)) and all(name in VALUE_FUNCTIONS - {"url"} for name in names)


def is_view_box(value: str) -> bool:
    parts = value.replace(",", " ").split()
    return len(parts) == VIEW_BOX_PARTS and all(NUMBER_PATTERN.match(part) for part in parts)


def is_filter_reference(value: str) -> bool:
    return value in FILTER_INPUTS or bool(ID_PATTERN.match(value))


def accepted_value(name: str, value: str) -> bool:  # noqa: PLR0911
    if name in LENGTH_ATTRIBUTES:
        return bool(LENGTH_PATTERN.match(value))
    if name in NUMBER_ATTRIBUTES:
        return bool(LENGTH_PATTERN.match(value))
    if name in NUMBER_LIST_ATTRIBUTES:
        return value.strip() == "none" or bool(NUMBER_LIST_PATTERN.match(value))
    if name in PAINT_ATTRIBUTES or name in REFERENCE_ATTRIBUTES:
        return is_safe_value(value)
    if name in TRANSFORM_ATTRIBUTES:
        return is_transform(value)
    if name in ENUMERATED_ATTRIBUTES:
        return value.strip() in ENUMERATED_ATTRIBUTES[name]
    if name == "viewBox":
        return is_view_box(value)
    if name == "preserveAspectRatio":
        return bool(PRESERVE_ASPECT_PATTERN.match(value))
    if name in {"in", "in2", "result"}:
        return is_filter_reference(value.strip())
    return False


def css_declarations(content: str | list[Node]) -> dict[str, str]:
    declared: dict[str, str] = {}
    for item in tinycss2.parse_declaration_list(content, skip_comments=True, skip_whitespace=True):
        if not isinstance(item, Declaration):
            continue
        name = item.lower_name
        value = tinycss2.serialize(item.value).strip()
        if name in STYLE_PROPERTIES and value and len(value) <= MAX_ATTRIBUTE_CHARS and accepted_value(name, value):
            declared[name] = value
    return declared


def class_rules(stylesheet: str) -> dict[str, dict[str, str]]:
    rules: dict[str, dict[str, str]] = {}
    for rule in tinycss2.parse_stylesheet(stylesheet, skip_comments=True, skip_whitespace=True):
        if not isinstance(rule, QualifiedRule):
            continue
        selectors = [part.strip() for part in tinycss2.serialize(rule.prelude).split(",")]
        matches = [CLASS_SELECTOR_PATTERN.match(selector) for selector in selectors]
        if not selectors or any(match is None for match in matches):
            continue
        declared = css_declarations(rule.content)
        for match in matches:
            if match is not None:
                rules.setdefault(match.group(1), {}).update(declared)
    return rules


def iter_elements(root: Element) -> Iterator[Element]:
    stack = [root]
    while stack:
        element = stack.pop()
        yield element
        stack.extend(reversed(list(element)))


def collect_class_styles(root: Element) -> dict[str, dict[str, str]]:
    styles: dict[str, dict[str, str]] = {}
    for element in iter_elements(root):
        namespace, name = local_name(element.tag)
        if namespace == SVG_NAMESPACE and name == STYLE_ELEMENT:
            text = "".join(element.itertext())
            if len(text) > MAX_ATTRIBUTE_CHARS:
                raise SvgUnsafeError("svg_attribute_too_long")
            for class_name, declared in class_rules(text).items():
                styles.setdefault(class_name, {}).update(declared)
    return styles


def reject_dangerous(name: str) -> None:
    if name in SCRIPT_ELEMENTS:
        raise SvgUnsafeError("svg_script")
    if name in FOREIGN_ELEMENTS:
        raise SvgUnsafeError("svg_foreign_content")
    if name in TEXT_ELEMENTS:
        raise SvgUnsafeError("svg_text_unsupported")


def styled_attributes(element: Element, walk: Walk) -> dict[str, str]:
    merged: dict[str, str] = {}
    for raw_name, value in element.attrib.items():
        namespace, name = local_name(raw_name)
        if len(value) > MAX_ATTRIBUTE_CHARS:
            raise SvgUnsafeError("svg_attribute_too_long")
        if name.lower().startswith("on"):
            raise SvgUnsafeError("svg_event_handler")
        if namespace is None or (namespace == XLINK_NAMESPACE and name == "href"):
            merged[name if namespace is None else "xlink:href"] = value
        else:
            walk.dropped_attributes += 1
    for class_name in merged.pop("class", "").split():
        if CLASS_PATTERN.match(class_name):
            merged.update(walk.class_styles.get(class_name, {}))
    style = merged.pop("style", None)
    if style is not None:
        merged.update(css_declarations(style))
    return merged


def reference_of(value: str) -> str | None:
    match = LOCAL_REFERENCE_PATTERN.match(value.strip())
    return match.group(1) if match is not None else None


def cleaned_reference(element_name: str, value: str) -> tuple[str, str] | None:
    target = reference_of(value)
    if target is None and value.strip():
        raise SvgUnsafeError("svg_external_reference")
    if element_name in REFERENCING_ELEMENTS and target is not None:
        return "href", f"#{target}"
    return None


def cleaned_path(value: str, walk: Walk) -> tuple[str, str]:
    if not PATH_DATA_PATTERN.match(value):
        raise SvgUnsafeError("svg_malformed")
    walk.path_chars += len(value)
    if walk.path_chars > MAX_PATH_CHARS:
        raise SvgUnsafeError("svg_path_too_long")
    return "d", " ".join(value.split())


def cleaned_attribute(element_name: str, name: str, value: str, walk: Walk) -> tuple[str, str] | None:
    if name in {"href", "xlink:href"}:
        return cleaned_reference(element_name, value)
    if name == "id":
        if not ID_PATTERN.match(value):
            return None
        walk.ids.add(value)
        return "id", value
    if name == "d":
        return cleaned_path(value, walk)
    if not all(reference_of(target) for target in URL_PATTERN.findall(value)):
        raise SvgUnsafeError("svg_external_reference")
    return (name, " ".join(value.split())) if accepted_value(name, value) else None


def clean_attributes(element_name: str, raw: dict[str, str], walk: Walk) -> dict[str, str]:
    cleaned: dict[str, str] = {}
    for name, value in raw.items():
        kept = cleaned_attribute(element_name, name, value, walk)
        if kept is None:
            walk.dropped_attributes += 1
        else:
            cleaned[kept[0]] = kept[1]
    return cleaned


def clean_element(element: Element, walk: Walk, depth: int) -> CleanNode | None:
    walk.elements += 1
    if walk.elements > MAX_ELEMENTS:
        raise SvgUnsafeError("svg_too_complex")
    if depth > MAX_DEPTH:
        raise SvgUnsafeError("svg_too_deep")
    namespace, name = local_name(element.tag)
    reject_dangerous(name)
    if namespace != SVG_NAMESPACE or name not in ALLOWED_ELEMENTS:
        walk.dropped_elements += 1
        for descendant in iter_elements(element):
            reject_dangerous(local_name(descendant.tag)[1])
        return None
    if name in FILTER_PRIMITIVES:
        walk.filter_primitives += 1
        if walk.filter_primitives > MAX_FILTER_PRIMITIVES:
            raise SvgUnsafeError("svg_too_complex")
    node = CleanNode(name, clean_attributes(name, styled_attributes(element, walk), walk))
    for child in element:
        cleaned = clean_element(child, walk, depth + 1)
        if cleaned is not None:
            node.children.append(cleaned)
    return node


def drop_dangling_references(node: CleanNode, ids: set[str], walk: Walk) -> None:
    for name, value in list(node.attributes.items()):
        targets = [reference_of(target) for target in URL_PATTERN.findall(value)]
        if name == "href":
            targets.append(reference_of(value))
        if any(target is None or target not in ids for target in targets):
            del node.attributes[name]
            walk.dropped_attributes += 1
    for child in node.children:
        drop_dangling_references(child, ids, walk)


def positive(value: float) -> bool:
    return math.isfinite(value) and 0 < value <= MAX_DIMENSION


def absolute_length(value: str | None) -> float | None:
    if value is None:
        return None
    match = LENGTH_PATTERN.match(value)
    if match is None or match.group(2) not in {None, "px"}:
        return None
    number = float(match.group(1))
    return number if positive(number) else None


def intrinsic_size(attributes: Mapping[str, str]) -> tuple[float, float]:
    width = absolute_length(attributes.get("width"))
    height = absolute_length(attributes.get("height"))
    view_box = attributes.get("viewBox")
    if view_box is not None:
        _, _, box_width, box_height = (float(part) for part in view_box.replace(",", " ").split())
        if not (positive(box_width) and positive(box_height)):
            raise SvgUnsafeError("svg_dimensions_invalid")
        if width is not None and height is not None:
            return width, height
        return box_width, box_height
    if width is None or height is None:
        raise SvgUnsafeError("svg_dimensions_invalid")
    return width, height


def escape_attribute(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def serialize(node: CleanNode, *, root: bool = False) -> str:
    attributes = dict(node.attributes)
    if root:
        attributes["xmlns"] = SVG_NAMESPACE
    rendered = "".join(f' {name}="{escape_attribute(attributes[name])}"' for name in sorted(attributes))
    if not node.children:
        return f"<{node.tag}{rendered}/>"
    inner = "".join(serialize(child) for child in node.children)
    return f"<{node.tag}{rendered}>{inner}</{node.tag}>"


def has_drawing(node: CleanNode) -> bool:
    return node.tag in SHAPE_ELEMENTS or any(has_drawing(child) for child in node.children)


def sanitize_svg(data: bytes) -> SanitizedSvg:
    root = parse_root(decode_source(data))
    walk = Walk(class_styles=collect_class_styles(root))
    cleaned = clean_element(root, walk, 1)
    if cleaned is None or not has_drawing(cleaned):
        raise SvgUnsafeError("svg_empty")
    drop_dangling_references(cleaned, walk.ids, walk)
    width, height = intrinsic_size(cleaned.attributes)
    markup = serialize(cleaned, root=True)
    return SanitizedSvg(
        markup=markup,
        width=width,
        height=height,
        sha256=hashlib.sha256(markup.encode("utf-8")).hexdigest(),
        dropped_elements=walk.dropped_elements,
        dropped_attributes=walk.dropped_attributes,
    )
