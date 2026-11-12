import re
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, field

from tree_sitter import Node

from motionile.engine.ai.scenes.js_analysis import (
    FreeReference,
    ParsedBuilder,
    analyze_references,
    line_of,
    text_of,
    walk,
)
from motionile.engine.ai.scenes.models import StaticFinding, StaticFindingCode

ALLOWED_GLOBALS = frozenset(
    {
        "ctx",
        "gsap",
        "Math",
        "Array",
        "Object",
        "Number",
        "String",
        "Boolean",
        "JSON",
        "Set",
        "Map",
        "Symbol",
        "Infinity",
        "NaN",
        "undefined",
        "document",
        "parseInt",
        "parseFloat",
        "isNaN",
        "isFinite",
        "RegExp",
        "Error",
    }
)
FORBIDDEN_GLOBALS = frozenset(
    {
        "window",
        "globalThis",
        "self",
        "top",
        "parent",
        "frames",
        "navigator",
        "location",
        "history",
        "fetch",
        "XMLHttpRequest",
        "WebSocket",
        "EventSource",
        "Worker",
        "SharedWorker",
        "WebAssembly",
        "localStorage",
        "sessionStorage",
        "indexedDB",
        "caches",
        "postMessage",
        "BroadcastChannel",
        "MessageChannel",
        "setTimeout",
        "setInterval",
        "setImmediate",
        "clearTimeout",
        "clearInterval",
        "requestAnimationFrame",
        "cancelAnimationFrame",
        "requestIdleCallback",
        "queueMicrotask",
        "Date",
        "performance",
        "eval",
        "Function",
        "require",
        "process",
        "module",
        "exports",
    }
)
DOCUMENT_METHODS = frozenset(
    {
        "createElement",
        "createElementNS",
        "createTextNode",
        "createDocumentFragment",
        "querySelector",
        "querySelectorAll",
        "getElementById",
    }
)
GUARDED_COMPUTED_OBJECTS = frozenset(
    {
        "document",
        "ctx",
        "Math",
        "Object",
        "gsap",
        "JSON",
        "Array",
        "Number",
        "String",
        "Boolean",
        "Set",
        "Map",
        "Symbol",
    }
)
FORBIDDEN_PROPERTIES = {
    "constructor": "reaches the Function constructor",
    "__proto__": "reaches the prototype chain",
    "__defineGetter__": "reaches the prototype chain",
    "__defineSetter__": "reaches the prototype chain",
    "__lookupGetter__": "reaches the prototype chain",
    "__lookupSetter__": "reaches the prototype chain",
    "ownerDocument": "reaches the document",
    "defaultView": "reaches the window",
    "contentWindow": "reaches the window",
    "contentDocument": "reaches the document",
    "getRootNode": "reaches the document",
    "cookie": "reads or writes cookies",
    "random": "is not deterministic; derive values from ctx",
    "ticker": "drives animation outside the scene timeline",
    "delayedCall": "drives animation outside the scene timeline",
    "insertAdjacentHTML": "injects markup",
}
HTML_SINK_PROPERTIES = frozenset({"innerHTML", "outerHTML", "srcdoc"})
FORBIDDEN_NODE_TYPES = {
    "await": "await",
    "async": "async functions",
    "yield": "yield",
    "with": "with statements",
    "import": "import",
    "export": "export",
    "this": "this",
}
FORBIDDEN_ELEMENTS = frozenset(
    {"script", "iframe", "object", "embed", "link", "meta", "base", "form", "video", "audio", "foreignobject", "style"}
)
ASSIGNMENT_TYPES = frozenset({"assignment_expression", "augmented_assignment_expression"})
ATTRIBUTE_SETTERS = {"setAttribute": 0, "setAttributeNS": 1}
ELEMENT_FACTORIES = {"createElement": 0, "createElementNS": 1}
HTML_COMMENT_OPEN = "<!--"
HTML_COMMENT_CLOSE = re.compile(r"^\s*-->")
SNIPPET_CHARS = 60
MEDIA_METHODS = frozenset({"image", "sequence"})
V2_FORBIDDEN_GLOBALS = frozenset({"OffscreenCanvas", "createImageBitmap", "ImageBitmap", "Worklet", "Blob", "URL"})
V2_FORBIDDEN_PROPERTIES = {
    "transferControlToOffscreen": "moves drawing off the scene clock",
    "getContext": "draws outside the runtime adapters; use ctx.canvas, ctx.three or ctx.pixi",
}
CONTEXT_RANDOM = "random"
LIBRARY_HELPERS: Mapping[str, str] = {
    "three": "three",
    "lottie": "lottie",
    "anime": "anime",
    "pixi": "pixi",
    "canvas": "canvas2d",
    "noise": "noise",
    "rough": "rough",
}
LIBRARY_LOOKUP_METHOD = "library"
COMPONENT_METHOD = "use"
RUNTIME_ASSET_METHODS = frozenset({"lottie"})
THREE_HELPER = "three"
THREE_ASSET_METHODS = frozenset({"gltf", "texture"})
UNWRAPPED_TYPES = frozenset({"parenthesized_expression"})
BINDING_FIELDS = {"variable_declarator": ("name", "value"), "assignment_expression": ("left", "right")}
CHAIN_FIELDS = {
    "member_expression": "object",
    "subscript_expression": "object",
    "call_expression": "function",
    "new_expression": "constructor",
}
PATTERN_SOURCES = {"variable_declarator": "value", "assignment_expression": "right"}


@dataclass(frozen=True, slots=True)
class BuilderPolicy:
    allowed_globals: frozenset[str] = ALLOWED_GLOBALS
    forbidden_globals: frozenset[str] = FORBIDDEN_GLOBALS
    guarded_objects: frozenset[str] = GUARDED_COMPUTED_OBJECTS
    forbidden_properties: Mapping[str, str] = field(default_factory=lambda: dict(FORBIDDEN_PROPERTIES))
    library_globals: Mapping[str, str] = field(default_factory=dict[str, str])
    banned_apis: Mapping[str, str] = field(default_factory=dict[str, str])
    scoped_bans: Mapping[str, tuple[str, frozenset[str]]] = field(default_factory=dict[str, tuple[str, frozenset[str]]])
    declared_libraries: frozenset[str] = frozenset()
    component_ids: frozenset[str] = frozenset()
    runtime_assets: Collection[str] | None = None
    libraries_enabled: bool = False


V1_POLICY = BuilderPolicy()


@dataclass(frozen=True, slots=True)
class BuilderContext:
    parsed: ParsedBuilder
    guarded_ids: frozenset[int]
    context_ids: frozenset[int] = frozenset()
    policy: BuilderPolicy = V1_POLICY


def builder_finding(code: StaticFindingCode, message: str, line: int, detail: str) -> StaticFinding:
    return StaticFinding(code=code, message=message, line=line, detail=detail)


def forbidden(message: str, line: int, detail: str) -> StaticFinding:
    return builder_finding(StaticFindingCode.BUILDER_FORBIDDEN_SYNTAX, message, line, detail)


STRING_TYPES = frozenset({"string", "template_string"})


def has_escape(node: Node | None) -> bool:
    return (
        node is not None
        and node.type in STRING_TYPES
        and any(child.type == "escape_sequence" for child in node.children)
    )


def string_value(node: Node | None) -> str | None:
    if node is None or node.type not in STRING_TYPES or has_escape(node):
        return None
    if any(child.type == "template_substitution" for child in node.children):
        return None
    return "".join(text_of(child) for child in node.children if child.type == "string_fragment")


def is_static_key(node: Node | None) -> bool:
    if node is None:
        return False
    return node.type == "number" or string_value(node) is not None


def library_global_finding(reference: FreeReference, library: str, policy: BuilderPolicy) -> StaticFinding:
    name = reference.name
    if library in policy.declared_libraries:
        return forbidden(
            f"`{name}` is not exposed to scene code; use the ctx helper for {library}", reference.line, name
        )
    return builder_finding(
        StaticFindingCode.LIBRARY_UNDECLARED,
        f"`{name}` belongs to the {library} library; add {library} to the module's libraries",
        reference.line,
        name,
    )


def reference_findings(reference: FreeReference, policy: BuilderPolicy = V1_POLICY) -> Iterator[StaticFinding]:
    name = reference.name
    if name == "document":
        yield from document_findings(reference)
    elif name in policy.forbidden_globals:
        yield forbidden(f"`{name}` is not available inside a scene builder", reference.line, name)
    elif name in policy.allowed_globals:
        return
    elif name in policy.library_globals:
        yield library_global_finding(reference, policy.library_globals[name], policy)
    else:
        yield builder_finding(
            StaticFindingCode.BUILDER_IDENTIFIER,
            f"`{name}` is not defined; declare it inside the builder or use ctx, gsap, Math, Array, Object, document",
            reference.line,
            name,
        )


def document_findings(reference: FreeReference) -> Iterator[StaticFinding]:
    parent = reference.node.parent
    if parent is not None and parent.type == "member_expression":
        target = parent.child_by_field_name("object")
        property_node = parent.child_by_field_name("property")
        if target is not None and target.id == reference.node.id and property_node is not None:
            method = text_of(property_node)
            if method in DOCUMENT_METHODS:
                return
            yield forbidden(f"`document.{method}` is not available; use ctx.root", reference.line, f"document.{method}")
            return
    yield forbidden("`document` may only be used to create or query elements", reference.line, "document")


def computed_access_findings(node: Node, context: BuilderContext) -> Iterator[StaticFinding]:
    target = node.child_by_field_name("object")
    index = node.child_by_field_name("index")
    if has_escape(index):
        yield forbidden("Escaped property names are not allowed", line_of(node), "escape")
        return
    literal = string_value(index)
    if literal is not None:
        yield from property_findings(literal, node, context)
        return
    if is_static_key(index):
        return
    if target is not None and target.type == "identifier" and target.id in context.guarded_ids:
        name = text_of(target)
        if name in context.policy.guarded_objects:
            yield forbidden(f"Computed property access on `{name}` is not allowed", line_of(node), name)


def is_assignment_target(node: Node) -> bool:
    parent = node.parent
    if parent is None or parent.type not in ASSIGNMENT_TYPES:
        return False
    left = parent.child_by_field_name("left")
    return left is not None and left.id == node.id


def chain_root(node: Node | None) -> Node | None:
    current = node
    while current is not None:
        if current.type == "parenthesized_expression" and current.named_children:
            current = current.named_children[0]
            continue
        field_name = CHAIN_FIELDS.get(current.type)
        if field_name is None:
            break
        current = current.child_by_field_name(field_name)
    return current if current is not None and current.type == "identifier" else None


def reaches_library(source: Node | None, owners: frozenset[str], context: BuilderContext) -> bool:
    root = chain_root(source)
    return root is not None and root.id in context.guarded_ids and text_of(root) in owners


def scoped_ban(name: str, source: Node | None, context: BuilderContext | None) -> str | None:
    if context is None:
        return None
    scoped = context.policy.scoped_bans.get(name)
    if scoped is None:
        return None
    library, owners = scoped
    return library if reaches_library(source, owners, context) else None


def banned_finding(name: str, library: str, node: Node, *, destructured: bool = False) -> StaticFinding:
    action = f"Destructuring `{name}`" if destructured else f"`.{name}`"
    return builder_finding(
        StaticFindingCode.LIBRARY_BANNED_API,
        f"{action} is banned while {library} is declared: it breaks deterministic rendering",
        line_of(node),
        name,
    )


def pattern_source(node: Node) -> Node | None:
    current = node.parent
    while current is not None:
        field_name = PATTERN_SOURCES.get(current.type)
        if field_name is not None:
            return current.child_by_field_name(field_name)
        current = current.parent
    return None


def is_context_random(name: str, node: Node, context: BuilderContext) -> bool:
    if name != CONTEXT_RANDOM or not context.policy.libraries_enabled or node.type != "member_expression":
        return False
    target = node.child_by_field_name("object")
    return target is not None and target.id in context.context_ids


def property_findings(name: str, node: Node, context: BuilderContext | None = None) -> Iterator[StaticFinding]:
    policy = context.policy if context is not None else V1_POLICY
    reason = policy.forbidden_properties.get(name)
    if reason is not None:
        if context is None or not is_context_random(name, node, context):
            yield forbidden(f"`.{name}` {reason}", line_of(node), name)
    elif name in policy.banned_apis:
        yield banned_finding(name, policy.banned_apis[name], node)
    elif (library := scoped_ban(name, node.child_by_field_name("object"), context)) is not None:
        yield banned_finding(name, library, node)
    elif name in HTML_SINK_PROPERTIES and is_assignment_target(node):
        yield forbidden(
            f"Assigning `.{name}` injects markup; build elements with document.createElement", line_of(node), name
        )


def member_findings(node: Node, context: BuilderContext) -> Iterator[StaticFinding]:
    property_node = node.child_by_field_name("property")
    if property_node is not None:
        yield from property_findings(text_of(property_node), node, context)


def pattern_findings(node: Node, context: BuilderContext) -> Iterator[StaticFinding]:
    if node.type == "shorthand_property_identifier_pattern":
        name = text_of(node)
    else:
        key = node.child_by_field_name("key")
        name = text_of(key) if key is not None else ""
    policy = context.policy
    if name in policy.forbidden_properties:
        yield forbidden(f"Destructuring `{name}` {policy.forbidden_properties[name]}", line_of(node), name)
    elif name in policy.banned_apis:
        yield banned_finding(name, policy.banned_apis[name], node, destructured=True)
    elif (library := scoped_ban(name, pattern_source(node), context)) is not None:
        yield banned_finding(name, library, node, destructured=True)


def call_literal(node: Node, position: int) -> str | None:
    arguments = node.child_by_field_name("arguments")
    if arguments is None or arguments.type != "arguments":
        return None
    items = arguments.named_children
    return string_value(items[position]) if position < len(items) else None


def call_findings(node: Node) -> Iterator[StaticFinding]:
    function = node.child_by_field_name("function")
    if function is None or function.type != "member_expression":
        return
    property_node = function.child_by_field_name("property")
    if property_node is None:
        return
    method = text_of(property_node)
    if method in ATTRIBUTE_SETTERS:
        attribute = call_literal(node, ATTRIBUTE_SETTERS[method])
        if attribute is not None and (attribute.lower().startswith("on") or attribute.lower() == "srcdoc"):
            yield forbidden(f"Setting the `{attribute}` attribute is not allowed", line_of(node), attribute)
    elif method in ELEMENT_FACTORIES:
        tag = call_literal(node, ELEMENT_FACTORIES[method])
        if tag is not None and tag.lower() in FORBIDDEN_ELEMENTS:
            yield forbidden(f"Creating a `{tag}` element is not allowed", line_of(node), tag)


def node_findings(node: Node, context: BuilderContext) -> Iterator[StaticFinding]:
    node_type = node.type
    if node_type in FORBIDDEN_NODE_TYPES:
        yield forbidden(f"`{node_type}` is not allowed in a scene builder", line_of(node), node_type)
    elif node_type == "member_expression":
        yield from member_findings(node, context)
    elif node_type == "subscript_expression":
        yield from computed_access_findings(node, context)
    elif node_type in {"shorthand_property_identifier_pattern", "pair_pattern"}:
        yield from pattern_findings(node, context)
    elif node_type == "call_expression":
        yield from call_findings(node)


def comment_marker_findings(lines: tuple[str, ...]) -> Iterator[StaticFinding]:
    for index, text in enumerate(lines[1:-2], start=1):
        if HTML_COMMENT_OPEN in text or HTML_COMMENT_CLOSE.match(text):
            snippet = text.strip()[:SNIPPET_CHARS]
            yield forbidden("HTML comment markers are not allowed in a scene builder", index, snippet)


def context_method(node: Node, context_ids: frozenset[int]) -> str | None:
    function = node.child_by_field_name("function")
    if function is None or function.type != "member_expression":
        return None
    target = function.child_by_field_name("object")
    property_node = function.child_by_field_name("property")
    if target is None or property_node is None or target.id not in context_ids:
        return None
    return text_of(property_node)


def media_call_method(node: Node, context_ids: frozenset[int]) -> str | None:
    method = context_method(node, context_ids)
    return method if method in MEDIA_METHODS else None


def first_argument(node: Node) -> Node | None:
    arguments = node.child_by_field_name("arguments")
    if arguments is None or arguments.type != "arguments" or not arguments.named_children:
        return None
    return arguments.named_children[0]


def media_findings(
    parsed: ParsedBuilder, context_ids: frozenset[int], available: Collection[str]
) -> list[StaticFinding]:
    body = parsed.body
    if body is None:
        return []
    findings: list[StaticFinding] = []
    for node in walk(body):
        if node.type != "call_expression":
            continue
        method = media_call_method(node, context_ids)
        if method is None:
            continue
        asset_id = string_value(first_argument(node))
        if asset_id is None:
            findings.append(
                builder_finding(
                    StaticFindingCode.ASSET_REFERENCE,
                    f"ctx.{method} takes the asset ID as a string literal",
                    line_of(node),
                    method,
                )
            )
        elif asset_id not in available:
            findings.append(
                builder_finding(
                    StaticFindingCode.ASSET_UNKNOWN,
                    f"ctx.{method} asks for asset {asset_id[:SNIPPET_CHARS]}, which is not available to this scene",
                    line_of(node),
                    asset_id[:SNIPPET_CHARS],
                )
            )
    return findings


def literal_argument_finding(node: Node, method: str, what: str) -> StaticFinding:
    return builder_finding(
        StaticFindingCode.ASSET_REFERENCE if what == "asset ID" else StaticFindingCode.BUILDER_FORBIDDEN_SYNTAX,
        f"ctx.{method} takes the {what} as a string literal",
        line_of(node),
        method,
    )


def helper_findings(node: Node, method: str, policy: BuilderPolicy) -> Iterator[StaticFinding]:
    library = LIBRARY_HELPERS.get(method)
    if library is not None and library not in policy.declared_libraries:
        yield builder_finding(
            StaticFindingCode.LIBRARY_UNDECLARED,
            f"ctx.{method} needs the {library} library; add it to the module's libraries",
            line_of(node),
            library,
        )
    if method in RUNTIME_ASSET_METHODS:
        asset_id = string_value(first_argument(node))
        if asset_id is None:
            yield literal_argument_finding(node, method, "asset ID")
        elif policy.runtime_assets is not None and asset_id not in policy.runtime_assets:
            yield builder_finding(
                StaticFindingCode.ASSET_UNKNOWN,
                f"ctx.{method} asks for runtime asset {asset_id[:SNIPPET_CHARS]}, which is not in the curated catalog",
                line_of(node),
                asset_id[:SNIPPET_CHARS],
            )


def lookup_findings(node: Node, method: str, policy: BuilderPolicy) -> Iterator[StaticFinding]:
    value = string_value(first_argument(node))
    if method == LIBRARY_LOOKUP_METHOD:
        if value is None:
            yield literal_argument_finding(node, method, "library name")
        elif value not in policy.declared_libraries:
            yield builder_finding(
                StaticFindingCode.LIBRARY_UNDECLARED,
                f"ctx.library asks for {value[:SNIPPET_CHARS]}, which the module does not declare",
                line_of(node),
                value[:SNIPPET_CHARS],
            )
    elif method == COMPONENT_METHOD:
        if value is None:
            yield literal_argument_finding(node, method, "component ID")
        elif value not in policy.component_ids:
            yield builder_finding(
                StaticFindingCode.COMPONENT_UNKNOWN,
                f"ctx.use mounts {value[:SNIPPET_CHARS]}, which is not one of the module's components",
                line_of(node),
                value[:SNIPPET_CHARS],
            )


def library_findings(parsed: ParsedBuilder, context_ids: frozenset[int], policy: BuilderPolicy) -> list[StaticFinding]:
    body = parsed.body
    if body is None or not policy.libraries_enabled:
        return []
    findings: list[StaticFinding] = []
    for node in walk(body):
        if node.type != "call_expression":
            continue
        method = context_method(node, context_ids)
        if method is None:
            continue
        findings.extend(helper_findings(node, method, policy))
        findings.extend(lookup_findings(node, method, policy))
    return findings


def unwrapped(node: Node | None) -> Node | None:
    current = node
    while current is not None and current.type in UNWRAPPED_TYPES:
        current = current.named_children[0] if current.named_children else None
    return current


def is_three_call(node: Node | None, context_ids: frozenset[int]) -> bool:
    target = unwrapped(node)
    return (
        target is not None and target.type == "call_expression" and context_method(target, context_ids) == THREE_HELPER
    )


@dataclass(frozen=True, slots=True)
class ThreeBindings:
    objects: frozenset[str] = frozenset()
    loaders: Mapping[str, str] = field(default_factory=dict[str, str])


def destructured_loaders(pattern: Node) -> Iterator[tuple[str, str]]:
    for child in pattern.named_children:
        if child.type == "shorthand_property_identifier_pattern" and text_of(child) in THREE_ASSET_METHODS:
            yield text_of(child), text_of(child)
        elif child.type == "pair_pattern":
            key = child.child_by_field_name("key")
            value = child.child_by_field_name("value")
            if key is not None and value is not None and value.type == "identifier":
                method = string_value(key) if key.type in STRING_TYPES else text_of(key)
                if method is not None and method in THREE_ASSET_METHODS:
                    yield text_of(value), method


def three_bindings(body: Node, context_ids: frozenset[int]) -> ThreeBindings:
    objects: set[str] = set()
    loaders: dict[str, str] = {}
    for node in walk(body):
        fields = BINDING_FIELDS.get(node.type)
        if fields is None:
            continue
        target = node.child_by_field_name(fields[0])
        if target is None or not is_three_call(node.child_by_field_name(fields[1]), context_ids):
            continue
        if target.type == "identifier":
            objects.add(text_of(target))
        elif target.type == "object_pattern":
            loaders.update(destructured_loaders(target))
    return ThreeBindings(frozenset(objects), loaders)


def is_three_api(node: Node | None, context_ids: frozenset[int], bindings: ThreeBindings) -> bool:
    target = unwrapped(node)
    if target is None:
        return False
    if target.type == "identifier":
        return text_of(target) in bindings.objects
    return is_three_call(target, context_ids)


def three_asset_method(node: Node, context_ids: frozenset[int], bindings: ThreeBindings) -> str | None:
    function = node.child_by_field_name("function")
    if function is not None and function.type == "identifier":
        return bindings.loaders.get(text_of(function))
    if function is None or function.type != "member_expression":
        return None
    property_node = function.child_by_field_name("property")
    if property_node is None or text_of(property_node) not in THREE_ASSET_METHODS:
        return None
    return (
        text_of(property_node) if is_three_api(function.child_by_field_name("object"), context_ids, bindings) else None
    )


def three_asset_calls(body: Node, context_ids: frozenset[int]) -> Iterator[tuple[Node, str]]:
    bindings = three_bindings(body, context_ids)
    for node in walk(body):
        if node.type != "call_expression":
            continue
        method = three_asset_method(node, context_ids, bindings)
        if method is not None:
            yield node, method


def three_asset_findings(
    parsed: ParsedBuilder, context_ids: frozenset[int], policy: BuilderPolicy
) -> list[StaticFinding]:
    body = parsed.body
    if body is None or not policy.libraries_enabled:
        return []
    findings: list[StaticFinding] = []
    for node, method in three_asset_calls(body, context_ids):
        asset_id = string_value(first_argument(node))
        if asset_id is None:
            findings.append(
                builder_finding(
                    StaticFindingCode.ASSET_REFERENCE,
                    f"three.{method} takes the asset ID as a string literal",
                    line_of(node),
                    method,
                )
            )
        elif policy.runtime_assets is not None and asset_id not in policy.runtime_assets:
            findings.append(
                builder_finding(
                    StaticFindingCode.ASSET_UNKNOWN,
                    f"three.{method} asks for runtime asset {asset_id[:SNIPPET_CHARS]}, "
                    "which is not in the curated catalog",
                    line_of(node),
                    asset_id[:SNIPPET_CHARS],
                )
            )
    return findings


def runtime_asset_calls(body: Node, context_ids: frozenset[int]) -> Iterator[Node]:
    three_calls = {node.id for node, _ in three_asset_calls(body, context_ids)}
    for node in walk(body):
        if node.type != "call_expression":
            continue
        if node.id in three_calls or context_method(node, context_ids) in RUNTIME_ASSET_METHODS:
            yield node


def runtime_asset_literals(parsed: ParsedBuilder) -> list[str]:
    body = parsed.body
    if body is None or parsed.problems:
        return []
    context_ids = analyze_references(parsed).context_ids
    found: list[str] = []
    for node in runtime_asset_calls(body, context_ids):
        asset_id = string_value(first_argument(node))
        if asset_id is not None:
            found.append(asset_id)
    return found


def syntax_findings(parsed: ParsedBuilder) -> list[StaticFinding]:
    return [
        builder_finding(StaticFindingCode.BUILDER_SYNTAX, problem.message, problem.line, "syntax")
        for problem in parsed.problems
    ]


def policy_findings(
    parsed: ParsedBuilder, available_assets: Collection[str] = (), policy: BuilderPolicy = V1_POLICY
) -> list[StaticFinding]:
    body = parsed.body
    if body is None:
        return []
    analysis = analyze_references(parsed)
    guarded_ids = frozenset(reference.node.id for reference in analysis.free) | analysis.context_ids
    context = BuilderContext(parsed, guarded_ids, analysis.context_ids, policy)
    findings: list[StaticFinding] = []
    for reference in analysis.free:
        findings.extend(reference_findings(reference, policy))
    for node in walk(body):
        findings.extend(node_findings(node, context))
    findings.extend(comment_marker_findings(parsed.lines))
    findings.extend(media_findings(parsed, analysis.context_ids, available_assets))
    findings.extend(library_findings(parsed, analysis.context_ids, policy))
    findings.extend(three_asset_findings(parsed, analysis.context_ids, policy))
    return findings


def check_builder(
    parsed: ParsedBuilder, available_assets: Collection[str] = (), policy: BuilderPolicy = V1_POLICY
) -> list[StaticFinding]:
    findings = syntax_findings(parsed) if parsed.problems else policy_findings(parsed, available_assets, policy)
    unique = {(item.code.value, item.line, item.detail, item.message): item for item in findings}
    return [unique[key] for key in sorted(unique, key=sort_key)]


def sort_key(key: tuple[str, int | None, str | None, str]) -> tuple[int, str, str, str]:
    code, line, detail, message = key
    return (line or 0, code, detail or "", message)
