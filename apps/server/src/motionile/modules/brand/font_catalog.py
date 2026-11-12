import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from motionile.modules.brand.repository import FontSeedRow

type FontCategory = Literal["sans", "serif", "display", "mono"]
type FontScript = Literal["latin", "devanagari"]

RUNTIME_PACKAGE: Final = "motionile.engine.render.runtime"
BRAND_RUNTIME_DIRECTORY: Final = "v1_1"
MANIFEST_NAME: Final = "manifest.json"
FONT_DIRECTORY: Final = "fonts/"
WOFF2_SUFFIX: Final = ".woff2"
DEVANAGARI_MARKER: Final = "-devanagari-"
LATIN_MARKER: Final = "-latin-"
SORT_STEP: Final = 10
FULL_RANGE: Final = (100, 200, 300, 400, 500, 600, 700, 800, 900)
LATIN: Final[tuple[FontScript, ...]] = ("latin",)
LATIN_DEVANAGARI: Final[tuple[FontScript, ...]] = ("latin", "devanagari")
DEFAULT_HEADING_FONT: Final = "inter"
DEFAULT_BODY_FONT: Final = "inter"
FALLBACK_FAMILY: Final = "Inter"


def weight_range(lowest: int, highest: int) -> tuple[int, ...]:
    return tuple(weight for weight in FULL_RANGE if lowest <= weight <= highest)


@dataclass(frozen=True, slots=True)
class CatalogFont:
    key: str
    family: str
    category: FontCategory
    scripts: tuple[FontScript, ...]
    weights: tuple[int, ...]
    is_variable: bool
    upstream_url: str


CATALOG: Final[tuple[CatalogFont, ...]] = (
    CatalogFont("inter", "Inter", "sans", LATIN, FULL_RANGE, True, "https://github.com/rsms/inter"),
    CatalogFont(
        "poppins",
        "Poppins",
        "sans",
        LATIN_DEVANAGARI,
        (400, 500, 600, 700),
        False,
        "https://github.com/itfoundry/Poppins",
    ),
    CatalogFont("mukta", "Mukta", "sans", LATIN_DEVANAGARI, (400, 600, 700), False, "https://github.com/EkType/Mukta"),
    CatalogFont("hind", "Hind", "sans", LATIN_DEVANAGARI, (400, 600, 700), False, "https://github.com/itfoundry/hind"),
    CatalogFont(
        "anek-devanagari",
        "Anek Devanagari",
        "sans",
        LATIN_DEVANAGARI,
        weight_range(100, 800),
        True,
        "https://github.com/EkType/Anek",
    ),
    CatalogFont(
        "montserrat", "Montserrat", "sans", LATIN, FULL_RANGE, True, "https://github.com/JulietaUla/Montserrat"
    ),
    CatalogFont("dm-sans", "DM Sans", "sans", LATIN, FULL_RANGE, True, "https://github.com/googlefonts/dm-fonts"),
    CatalogFont(
        "space-grotesk",
        "Space Grotesk",
        "sans",
        LATIN,
        weight_range(300, 700),
        True,
        "https://github.com/floriankarsten/space-grotesk",
    ),
    CatalogFont("geist", "Geist", "sans", LATIN, FULL_RANGE, True, "https://github.com/vercel/geist-font"),
    CatalogFont(
        "noto-sans", "Noto Sans", "sans", LATIN, FULL_RANGE, True, "https://github.com/notofonts/latin-greek-cyrillic"
    ),
    CatalogFont(
        "baloo-2",
        "Baloo 2",
        "display",
        LATIN_DEVANAGARI,
        weight_range(400, 800),
        True,
        "https://github.com/EkType/Baloo2",
    ),
    CatalogFont(
        "teko", "Teko", "display", LATIN_DEVANAGARI, weight_range(300, 700), True, "https://github.com/googlefonts/teko"
    ),
    CatalogFont(
        "oswald", "Oswald", "display", LATIN, weight_range(200, 700), True, "https://github.com/googlefonts/OswaldFont"
    ),
    CatalogFont(
        "bebas-neue", "Bebas Neue", "display", LATIN, (400,), False, "https://github.com/dharmatype/Bebas-Neue"
    ),
    CatalogFont("fraunces", "Fraunces", "serif", LATIN, FULL_RANGE, True, "https://github.com/undercasetype/Fraunces"),
    CatalogFont(
        "noto-serif",
        "Noto Serif",
        "serif",
        LATIN,
        FULL_RANGE,
        True,
        "https://github.com/notofonts/latin-greek-cyrillic",
    ),
    CatalogFont(
        "noto-serif-devanagari",
        "Noto Serif Devanagari",
        "serif",
        LATIN_DEVANAGARI,
        FULL_RANGE,
        True,
        "https://github.com/notofonts/devanagari",
    ),
    CatalogFont(
        "roboto-slab",
        "Roboto Slab",
        "serif",
        LATIN,
        FULL_RANGE,
        True,
        "https://github.com/googlefonts/robotoslab",
    ),
    CatalogFont("geist-mono", "Geist Mono", "mono", LATIN, FULL_RANGE, True, "https://github.com/vercel/geist-font"),
)


class ManifestModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True, validate_by_alias=True, extra="ignore")


class ManifestComponent(ManifestModel):
    name: str = Field(min_length=1, max_length=120)
    package: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=40)
    license: str = Field(min_length=1, max_length=120)
    license_url: str = Field(pattern=r"^https://\S+$", max_length=2000)
    upstream_url: str | None = Field(default=None, pattern=r"^https://\S+$", max_length=2000)
    reserved_font_name: str | None = Field(default=None, min_length=1, max_length=80)


class ManifestFile(ManifestModel):
    path: str = Field(min_length=1, max_length=300)


class RuntimeManifest(ManifestModel):
    runtime: str
    components: list[ManifestComponent]
    files: list[ManifestFile]


class FontManifestError(ValueError):
    pass


def manifest_path() -> Path:
    return Path(str(resources.files(RUNTIME_PACKAGE).joinpath(BRAND_RUNTIME_DIRECTORY, MANIFEST_NAME)))


def parse_manifest(source: str) -> RuntimeManifest:
    try:
        return RuntimeManifest.model_validate(json.loads(source))
    except (ValueError, ValidationError) as error:
        raise FontManifestError(f"the runtime manifest is invalid: {error}") from error


def font_files_of(manifest: RuntimeManifest, key: str) -> list[str]:
    prefix = f"{FONT_DIRECTORY}{key}-"
    return [item.path for item in manifest.files if item.path.startswith(prefix) and item.path.endswith(WOFF2_SUFFIX)]


def bundled_scripts(font: CatalogFont, files: Sequence[str]) -> list[str]:
    scripts: list[str] = []
    for script in font.scripts:
        marker = DEVANAGARI_MARKER if script == "devanagari" else LATIN_MARKER
        if not any(marker in path for path in files):
            raise FontManifestError(f"{font.family} claims the {script} script but the runtime bundles no such file")
        scripts.append(script)
    return scripts


def seed_rows(manifest: RuntimeManifest, catalog: Sequence[CatalogFont] = CATALOG) -> list[FontSeedRow]:
    components: Mapping[str, ManifestComponent] = {component.name: component for component in manifest.components}
    rows: list[FontSeedRow] = []
    for index, font in enumerate(catalog):
        component = components.get(font.family)
        if component is None:
            raise FontManifestError(f"the runtime manifest does not list {font.family}")
        files = font_files_of(manifest, font.key)
        if not files:
            raise FontManifestError(f"the runtime manifest bundles no font file for {font.family}")
        rows.append(
            FontSeedRow(
                key=font.key,
                family=font.family,
                category=font.category,
                scripts=bundled_scripts(font, files),
                weights=list(font.weights),
                is_variable=font.is_variable,
                license_name=component.license,
                license_url=component.license_url,
                upstream_url=component.upstream_url or font.upstream_url,
                source_package=component.package,
                source_version=component.version,
                reserved_font_name=component.reserved_font_name,
                sort_order=index * SORT_STEP,
                is_enabled=component.reserved_font_name is None,
            )
        )
    return rows


def catalog_font(key: str) -> CatalogFont | None:
    return next((font for font in CATALOG if font.key == key), None)
