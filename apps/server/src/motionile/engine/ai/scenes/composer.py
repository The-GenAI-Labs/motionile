import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from typing import Protocol

from pydantic import JsonValue

from motionile.engine.ai.scenes.highlight import highlighted_payload
from motionile.engine.ai.scenes.js_analysis import normalize_source
from motionile.engine.ai.scenes.models import ComponentUse, ComposableModule, SceneModuleV2, declared_components
from motionile.engine.ai.scenes.static_checks import job_libraries
from motionile.engine.ai.scenes.style_tokens import StyleTokens
from motionile.engine.ai.scenes.svg_assets import check_svg_asset
from motionile.engine.brand import BrandTokens
from motionile.engine.media import SceneAssetRef
from motionile.engine.render.library_rules import LibraryRules, load_library_rules
from motionile.engine.render.media import BRAND_INTRO_SCENE_ID, BRAND_OUTRO_SCENE_ID, RESERVED_SCENE_IDS
from motionile.engine.render.runtime import RuntimeVersion
from motionile.engine.render.runtime.components import ComponentCatalog, load_component_catalog

TOKENS_STYLE_ID = "mo-style-tokens"
TOKENS_SELECTOR = "html[data-aspect]"
SCENE_STYLE_ATTRIBUTE = "data-mo-scene-style"
CLOSING_TAG_OPEN = "</"
ESCAPED_CLOSING_TAG_OPEN = "<\\/"
COMMENT_OPEN = "<!--"
ESCAPED_COMMENT_OPEN = "<\\!--"
BRAND_SCENE_CLASS = "mo-scene mo-brand-scene"
LOGO_REVEAL_BUILDER = "Motionile.templates.logoReveal(ctx);"
END_CARD_BUILDER = "Motionile.templates.endCard(ctx);"
CODE_BLOCK_COMPONENT = "codeBlock"
END_CARD_COMPONENT = "endCard"
HIGHLIGHTED_PROP = "highlighted"


def runtime_url(version: RuntimeVersion, path: str) -> str:
    return f"{version.base_url}{path}"


BASE_STYLESHEET_URL = runtime_url(RuntimeVersion.V1, "base.css")
GSAP_SCRIPT_URL = runtime_url(RuntimeVersion.V1, "gsap/gsap.min.js")
RUNTIME_SCRIPT_URL = runtime_url(RuntimeVersion.V1, "motionile.js")


class ComposeError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class LibrarySources:
    rules: LibraryRules
    components: ComponentCatalog


def default_library_sources() -> LibrarySources:
    return LibrarySources(load_library_rules(), load_component_catalog())


class ComposableScene(Protocol):
    @property
    def id(self) -> str: ...


class ComposableStoryboard(Protocol):
    @property
    def title(self) -> str: ...

    @property
    def language(self) -> str: ...

    @property
    def aspects(self) -> Sequence[str]: ...

    @property
    def scenes(self) -> Sequence[ComposableScene]: ...


def escape_embedded(text: str) -> str:
    return (
        normalize_source(text)
        .replace(CLOSING_TAG_OPEN, ESCAPED_CLOSING_TAG_OPEN)
        .replace(COMMENT_OPEN, ESCAPED_COMMENT_OPEN)
    )


def index_modules(
    modules: Sequence[ComposableModule], storyboard: ComposableStoryboard
) -> Mapping[str, ComposableModule]:
    indexed: dict[str, ComposableModule] = {}
    for module in modules:
        if module.scene_id in indexed:
            raise ComposeError(f"Scene {module.scene_id} has more than one module")
        indexed[module.scene_id] = module
    expected = [scene.id for scene in storyboard.scenes]
    missing = [scene_id for scene_id in expected if scene_id not in indexed]
    extra = sorted(set(indexed) - set(expected))
    if missing:
        raise ComposeError(f"No module for scene {', '.join(missing)}")
    if extra:
        raise ComposeError(f"Modules for scenes that are not in the storyboard: {', '.join(extra)}")
    return indexed


def tokens_style(tokens: StyleTokens) -> list[str]:
    if not tokens.has_overrides:
        return []
    return [f'<style id="{TOKENS_STYLE_ID}">{TOKENS_SELECTOR}{{{tokens.css_declarations}}}</style>']


def scene_style(module: ComposableModule) -> list[str]:
    css = escape_embedded(module.css).strip()
    if not css:
        return []
    return [f'<style {SCENE_STYLE_ATTRIBUTE}="{module.scene_id}">', css, "</style>"]


def asset_markup(module: ComposableModule) -> list[str]:
    lines: list[str] = []
    for asset in module.assets:
        if check_svg_asset(asset):
            raise ComposeError(f"Asset {asset.id} of scene {module.scene_id} is not a safe SVG")
        lines.append(f'<div data-asset="{asset.id}">{asset.svg.strip()}</div>')
    return lines


def scene_section(module: ComposableModule) -> list[str]:
    return [
        f'<section class="mo-scene {module.root_class}" data-scene="{module.scene_id}">',
        *asset_markup(module),
        "</section>",
    ]


def composed_props(component: ComponentUse) -> dict[str, JsonValue]:
    props = dict(component.props)
    if component.name == CODE_BLOCK_COMPONENT:
        code = props.get("code")
        language = props.get("language")
        props[HIGHLIGHTED_PROP] = highlighted_payload(
            code if isinstance(code, str) else "", language if isinstance(language, str) else "text"
        )
    return props


def embedded_json(value: JsonValue) -> str:
    return escape_embedded(json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")))


def declaration_lines(module: ComposableModule) -> list[str]:
    if not isinstance(module, SceneModuleV2):
        return []
    components: list[JsonValue] = [
        {"id": component.id, "name": component.name, "props": composed_props(component)}
        for component in module.components
    ]
    libraries: list[JsonValue] = list(module.libraries)
    return [f"      libraries: {embedded_json(libraries)},", f"      components: {embedded_json(components)},"]


def scene_registration(module: ComposableModule) -> list[str]:
    builder = escape_embedded(module.builder).strip("\n")
    return registration(module.scene_id, builder, declaration_lines(module))


def registration(scene_id: str, builder: str, declarations: Sequence[str] = ()) -> list[str]:
    return [
        "    {",
        f"      id: {json.dumps(scene_id)},",
        *declarations,
        "      build(ctx) {",
        builder,
        "      },",
        "    },",
    ]


def brand_section(scene_id: str) -> list[str]:
    return [f'<section class="{BRAND_SCENE_CLASS}" data-scene="{scene_id}">', "</section>"]


def brand_scene_ids(brand: BrandTokens | None) -> tuple[list[str], list[str]]:
    if brand is None:
        return [], []
    leading = [BRAND_INTRO_SCENE_ID] if brand.intro.enabled else []
    trailing = [BRAND_OUTRO_SCENE_ID] if brand.end_card.enabled else []
    return leading, trailing


def composed_scene_ids(storyboard: ComposableStoryboard, brand: BrandTokens | None = None) -> list[str]:
    leading, trailing = brand_scene_ids(brand)
    return [*leading, *(scene.id for scene in storyboard.scenes), *trailing]


def check_reserved_ids(storyboard: ComposableStoryboard) -> None:
    reserved = sorted({scene.id for scene in storyboard.scenes} & RESERVED_SCENE_IDS)
    if reserved:
        raise ComposeError(f"Scene IDs {', '.join(reserved)} are reserved for brand scenes")


def check_assets(assets: Sequence[SceneAssetRef]) -> None:
    identifiers = [asset.asset_id for asset in assets]
    if len(set(identifiers)) != len(identifiers):
        raise ComposeError("Available assets must be unique")


def uses_libraries(modules: Sequence[ComposableModule]) -> bool:
    return any(isinstance(module, SceneModuleV2) for module in modules)


def choose_runtime(
    brand: BrandTokens | None, assets: Sequence[SceneAssetRef], modules: Sequence[ComposableModule] = ()
) -> RuntimeVersion:
    if uses_libraries(modules):
        return RuntimeVersion.V1_2
    return RuntimeVersion.V1_1 if brand is not None or assets else RuntimeVersion.V1


def library_head_lines(  # noqa: PLR0913
    storyboard: ComposableStoryboard,
    tokens: StyleTokens,
    ordered: Sequence[ComposableModule],
    sources: LibrarySources,
    *,
    branded: bool,
    template_components: Sequence[str] = (),
) -> list[str]:
    version = RuntimeVersion.V1_2
    libraries = job_libraries(ordered, sources.components)
    component_names = [
        *template_components,
        *(component.name for module in ordered for component in declared_components(module)),
    ]
    lines = [
        "<!doctype html>",
        f'<html lang="{escape(storyboard.language, quote=True)}">',
        "<head>",
        '<meta charset="utf-8">',
        f"<title>{escape(storyboard.title, quote=False)}</title>",
        f'<link rel="stylesheet" href="{runtime_url(version, "base.css")}">',
    ]
    lines.extend(
        f'<link rel="stylesheet" href="{item.url}" integrity="{item.integrity}" crossorigin="anonymous">'
        for item in sources.rules.styles(libraries)
    )
    if not branded:
        lines.extend(tokens_style(tokens))
    for module in ordered:
        lines.extend(scene_style(module))
    lines.append(f'<script src="{runtime_url(version, "motionile.js")}"></script>')
    lines.extend(
        f'<script src="{item.url}" integrity="{item.integrity}" crossorigin="anonymous"></script>'
        for item in sources.rules.scripts(libraries)
    )
    lines.extend(
        f'<script src="{runtime_url(version, script)}"></script>'
        for script in sources.components.scripts(component_names)
    )
    lines.append("</head>")
    return lines


def head_lines(
    storyboard: ComposableStoryboard,
    tokens: StyleTokens,
    ordered: Sequence[ComposableModule],
    version: RuntimeVersion,
    *,
    branded: bool,
) -> list[str]:
    lines = [
        "<!doctype html>",
        f'<html lang="{escape(storyboard.language, quote=True)}">',
        "<head>",
        '<meta charset="utf-8">',
        f"<title>{escape(storyboard.title, quote=False)}</title>",
        f'<link rel="stylesheet" href="{runtime_url(version, "base.css")}">',
        *([] if branded else tokens_style(tokens)),
    ]
    for module in ordered:
        lines.extend(scene_style(module))
    lines.extend(
        [
            f'<script src="{runtime_url(version, "gsap/gsap.min.js")}"></script>',
            f'<script src="{runtime_url(version, "motionile.js")}"></script>',
            "</head>",
        ]
    )
    return lines


def compose(  # noqa: PLR0913
    modules: Sequence[ComposableModule],
    storyboard: ComposableStoryboard,
    tokens: StyleTokens,
    *,
    brand: BrandTokens | None = None,
    assets: Sequence[SceneAssetRef] = (),
    sources: LibrarySources | None = None,
) -> str:
    indexed = index_modules(modules, storyboard)
    ordered = [indexed[scene.id] for scene in storyboard.scenes]
    version = choose_runtime(brand, assets, ordered)
    if brand is not None:
        check_reserved_ids(storyboard)
    check_assets(assets)
    leading, trailing = brand_scene_ids(brand)
    if version is RuntimeVersion.V1_2:
        library_sources = sources if sources is not None else default_library_sources()
        lines = library_head_lines(
            storyboard,
            tokens,
            ordered,
            library_sources,
            branded=brand is not None,
            template_components=[END_CARD_COMPONENT] if trailing else [],
        )
    else:
        lines = head_lines(storyboard, tokens, ordered, version, branded=brand is not None)
    lines.extend(["<body>", '<main class="mo-stage">'])
    for scene_id in leading:
        lines.extend(brand_section(scene_id))
    for module in ordered:
        lines.extend(scene_section(module))
    for scene_id in trailing:
        lines.extend(brand_section(scene_id))
    lines.extend(
        [
            "</main>",
            "<script>",
            "Motionile.composition({",
            f"  aspects: {json.dumps(list(storyboard.aspects))},",
            "  scenes: [",
        ]
    )
    for scene_id in leading:
        lines.extend(registration(scene_id, f"        {LOGO_REVEAL_BUILDER}"))
    for module in ordered:
        lines.extend(scene_registration(module))
    for scene_id in trailing:
        lines.extend(registration(scene_id, f"        {END_CARD_BUILDER}"))
    lines.extend(["  ],", "});", "</script>", "</body>", "</html>", ""])
    return "\n".join(lines)
