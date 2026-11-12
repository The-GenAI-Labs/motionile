import re
from collections.abc import Iterator

from tree_sitter import Node

from motionile.engine.ai.scenes.builder_checks import (
    ASSIGNMENT_TYPES,
    BuilderPolicy,
    builder_finding,
    string_value,
)
from motionile.engine.ai.scenes.js_analysis import ParsedBuilder, analyze_references, line_of, text_of, walk
from motionile.engine.ai.scenes.models import StaticFinding, StaticFindingCode

ROUGH_GLOBAL = "rough"
ROUGH_LIBRARY = "rough"
LOTTIE_LIBRARY = "lottie"
ROUGH_CONFIG_POSITIONS = {"svg": 1, "canvas": 1, "generator": 0}
SEED_KEY = "seed"
OPTIONS_KEY = "options"
LOTTIE_CLASS_NAMES = frozenset({"lottie", "bodymovin"})
CLASS_LIST_METHODS = frozenset({"add", "toggle", "replace"})
CLASS_PROPERTIES = frozenset({"className"})
CLASS_TOKEN = re.compile(r"[^\s]+")
ZERO_NUMBER_CHARACTERS = "0._xXbBoOn"


def seed_finding(node: Node, message: str, detail: str) -> StaticFinding:
    return builder_finding(StaticFindingCode.LIBRARY_SEED_REQUIRED, message, line_of(node), detail)


def call_arguments(node: Node) -> list[Node]:
    arguments = node.child_by_field_name("arguments")
    return [] if arguments is None or arguments.type != "arguments" else list(arguments.named_children)


def object_pair(node: Node | None, key: str) -> Node | None:
    if node is None or node.type != "object":
        return None
    for child in node.named_children:
        if child.type == "pair":
            name = child.child_by_field_name("key")
            if name is not None and (text_of(name) == key or string_value(name) == key):
                return child.child_by_field_name("value")
        elif child.type == "shorthand_property_identifier" and text_of(child) == key:
            return child
    return None


def is_zero(node: Node | None) -> bool:
    return node is not None and node.type == "number" and not text_of(node).strip(ZERO_NUMBER_CHARACTERS)


def has_seed(config: Node | None) -> bool:
    seed = object_pair(object_pair(config, OPTIONS_KEY), SEED_KEY)
    return seed is not None and not is_zero(seed)


def rough_method(node: Node, free_ids: frozenset[int]) -> str | None:
    function = node.child_by_field_name("function")
    if function is None or function.type != "member_expression":
        return None
    target = function.child_by_field_name("object")
    property_node = function.child_by_field_name("property")
    if target is None or property_node is None or target.type != "identifier" or target.id not in free_ids:
        return None
    method = text_of(property_node)
    return method if text_of(target) == ROUGH_GLOBAL and method in ROUGH_CONFIG_POSITIONS else None


def rough_findings(node: Node, free_ids: frozenset[int]) -> Iterator[StaticFinding]:
    method = rough_method(node, free_ids)
    if method is None:
        return
    arguments = call_arguments(node)
    position = ROUGH_CONFIG_POSITIONS[method]
    config = arguments[position] if position < len(arguments) else None
    if not has_seed(config):
        yield seed_finding(
            node,
            f"rough.{method} needs a fixed seed: pass {{ options: {{ seed: <a non-zero number> }} }}",
            f"rough.{method}",
        )


def zero_seed_findings(node: Node) -> Iterator[StaticFinding]:
    if node.type != "pair":
        return
    key = node.child_by_field_name("key")
    named_seed = key is not None and (text_of(key) == SEED_KEY or string_value(key) == SEED_KEY)
    if named_seed and is_zero(node.child_by_field_name("value")):
        yield seed_finding(node, "A seed of 0 turns Rough.js randomness back on; use a non-zero seed", SEED_KEY)


def class_tokens(value: str | None) -> frozenset[str]:
    return frozenset(CLASS_TOKEN.findall(value.lower())) if value is not None else frozenset()


def lottie_class_finding(node: Node, tokens: frozenset[str]) -> Iterator[StaticFinding]:
    found = sorted(tokens & LOTTIE_CLASS_NAMES)
    if found:
        yield builder_finding(
            StaticFindingCode.LIBRARY_BANNED_API,
            f"The class `{found[0]}` makes lottie-web start animations on its own; use ctx.lottie",
            line_of(node),
            f"class:{found[0]}",
        )


def class_call_findings(node: Node) -> Iterator[StaticFinding]:
    function = node.child_by_field_name("function")
    if function is None or function.type != "member_expression":
        return
    property_node = function.child_by_field_name("property")
    target = function.child_by_field_name("object")
    if property_node is None:
        return
    method = text_of(property_node)
    arguments = call_arguments(node)
    if method in CLASS_LIST_METHODS and target is not None and target.type == "member_expression":
        list_property = target.child_by_field_name("property")
        if list_property is not None and text_of(list_property) == "classList":
            tokens = frozenset(token for argument in arguments for token in class_tokens(string_value(argument)))
            yield from lottie_class_finding(node, tokens)
    elif method == "setAttribute" and len(arguments) >= 2 and string_value(arguments[0]) == "class":  # noqa: PLR2004
        yield from lottie_class_finding(node, class_tokens(string_value(arguments[1])))


def class_assignment_findings(node: Node) -> Iterator[StaticFinding]:
    if node.type not in ASSIGNMENT_TYPES:
        return
    left = node.child_by_field_name("left")
    if left is None or left.type != "member_expression":
        return
    property_node = left.child_by_field_name("property")
    if property_node is not None and text_of(property_node) in CLASS_PROPERTIES:
        yield from lottie_class_finding(node, class_tokens(string_value(node.child_by_field_name("right"))))


def library_rule_findings(parsed: ParsedBuilder, policy: BuilderPolicy) -> list[StaticFinding]:
    body = parsed.body
    if body is None or parsed.problems or not policy.libraries_enabled:
        return []
    analysis = analyze_references(parsed)
    free_ids = frozenset(reference.node.id for reference in analysis.free)
    rough = ROUGH_LIBRARY in policy.declared_libraries
    findings: list[StaticFinding] = []
    for node in walk(body):
        if node.type == "call_expression":
            findings.extend(class_call_findings(node))
            if rough:
                findings.extend(rough_findings(node, free_ids))
        elif rough:
            findings.extend(zero_seed_findings(node))
        findings.extend(class_assignment_findings(node))
    return findings
