import json
import re
from importlib import resources

import pytest

from motionile.engine.render.runtime import (
    RUNTIME_BASE_PATHS,
    RUNTIME_V1_1_BASE_URL,
    RuntimeBundle,
    RuntimeCatalog,
    RuntimeVersion,
    load_runtime_bundle,
    load_runtime_catalog,
    read_manifest,
    runtime_version_of_path,
)
from motionile.engine.render.runtime.manifest import (
    BRAND_FONTS,
    V1_1_DIRECTORY,
    brand_font,
    build_manifest,
    build_manifest_v1_1,
)

RUNTIME_PACKAGE = "motionile.engine.render.runtime"
FAMILY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ]{0,79}$")
KEY_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
EXCLUDED_RFN_FAMILIES = {"Playfair Display", "Lora", "Merriweather", "DM Serif Display", "Source Serif 4"}
ADDED_FAMILIES = {
    "Poppins",
    "Mukta",
    "Hind",
    "Baloo 2",
    "Anek Devanagari",
    "Noto Serif Devanagari",
    "Teko",
    "Inter",
    "Montserrat",
    "DM Sans",
    "Space Grotesk",
    "Oswald",
    "Bebas Neue",
    "Fraunces",
    "Noto Serif",
    "Roboto Slab",
}
ADDED_FONT_BUDGET_BYTES = 1_900_000


def v1_1_text(name: str) -> str:
    return resources.files(RUNTIME_PACKAGE).joinpath(V1_1_DIRECTORY, name).read_text(encoding="utf-8")


def test_versions_have_their_own_paths_and_contracts() -> None:
    assert RuntimeVersion.V1.base_path == "/v1/"
    assert RuntimeVersion.V1_1.base_path == "/v1.1/"
    assert RuntimeVersion.V1_1.contract == "runtime@1.1"
    assert RUNTIME_V1_1_BASE_URL == "https://runtime.motionile.local/v1.1/"
    assert set(RUNTIME_BASE_PATHS) == {"/v1/", "/v1.1/", "/v1.2/"}
    assert runtime_version_of_path("/v1.1/base.css") is RuntimeVersion.V1_1
    assert runtime_version_of_path("/v1/base.css") is RuntimeVersion.V1
    assert runtime_version_of_path("/assets/x") is None


def test_the_committed_v1_1_manifest_equals_a_fresh_build() -> None:
    committed = json.loads(v1_1_text("manifest.json"))

    assert committed == build_manifest_v1_1()


def test_the_v1_manifest_is_unchanged_by_the_new_version() -> None:
    assert read_manifest(RuntimeVersion.V1) == build_manifest()
    assert load_runtime_bundle().version == "v1"


def test_v1_1_shares_the_immutable_v1_vendor_files_byte_for_byte() -> None:
    v1 = load_runtime_bundle(RuntimeVersion.V1)
    v1_1 = load_runtime_bundle(RuntimeVersion.V1_1)

    for path in ("gsap/gsap.min.js", "gsap/LICENSE.md", "fonts/geist-latin-wght-normal.woff2"):
        first, second = v1.asset(path), v1_1.asset(path)
        assert first is not None
        assert second is not None
        assert first.sha256 == second.sha256


def test_v1_1_authored_files_differ_from_v1() -> None:
    v1 = load_runtime_bundle(RuntimeVersion.V1)
    v1_1 = load_runtime_bundle(RuntimeVersion.V1_1)

    for path in ("base.css", "motionile.js", "fonts/fonts.css"):
        first, second = v1.asset(path), v1_1.asset(path)
        assert first is not None
        assert second is not None
        assert first.sha256 != second.sha256


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://runtime.motionile.local/v1.1/base.css", "v1.1"),
        ("https://runtime.motionile.local/v1/base.css", "v1"),
        ("https://runtime.motionile.local/v1.1/fonts/inter-latin-wght-normal.woff2", "v1.1"),
        ("https://runtime.motionile.local/v1/fonts/inter-latin-wght-normal.woff2", None),
        ("https://runtime.motionile.local/v1.2/base.css", "v1.2"),
        ("https://runtime.motionile.local/v1.3/base.css", None),
        ("https://runtime.motionile.local:8443/v1.1/base.css", None),
        ("https://runtime.motionile.local:bad/v1.1/base.css", None),
        ("http://runtime.motionile.local/v1.1/base.css", None),
        ("https://runtime.motionile.local/assets/x/y/z", None),
    ],
)
def test_the_catalog_serves_each_version_only_under_its_own_path(url: str, expected: str | None) -> None:
    catalog = load_runtime_catalog()
    asset = catalog.asset_for_url(url)

    if expected is None:
        assert asset is None
    else:
        assert asset is not None
        assert catalog.bundle(RuntimeVersion(expected)).asset_for_url(url) is asset


def test_an_empty_catalog_serves_nothing() -> None:
    catalog = RuntimeCatalog({RuntimeVersion.V1_1: RuntimeBundle({}, {}, RuntimeVersion.V1_1)})

    assert catalog.versions == (RuntimeVersion.V1_1,)
    assert catalog.asset_for_url("https://runtime.motionile.local/v1.1/base.css") is None


def test_the_font_library_holds_the_curated_families_without_reserved_names() -> None:
    families = {font.family for font in BRAND_FONTS}

    assert families >= ADDED_FAMILIES
    assert families >= {"Geist", "Geist Mono", "Noto Sans", "Noto Sans Devanagari"}
    assert not families & EXCLUDED_RFN_FAMILIES
    assert len({font.key for font in BRAND_FONTS}) == len(BRAND_FONTS)
    for font in BRAND_FONTS:
        assert KEY_PATTERN.match(font.key)
        assert FAMILY_PATTERN.match(font.family)
        assert set(font.scripts) <= {"latin", "devanagari"}
        assert font.weights
        assert set(font.weights) <= set(range(100, 1000, 100))
        assert font.category in {"sans", "serif", "display", "mono"}


def test_manifest_font_entries_carry_licences_and_hashes_of_served_files() -> None:
    manifest = read_manifest(RuntimeVersion.V1_1)
    bundle = load_runtime_bundle(RuntimeVersion.V1_1)
    entries = manifest["fonts"]["families"]

    assert manifest["fonts"]["verifiedOn"] == "2026-11-06"
    assert [entry["key"] for entry in entries] == [font.key for font in BRAND_FONTS]
    for entry in entries:
        assert entry["reservedFontName"] is None
        assert entry["licenseUrl"].startswith("https://")
        assert bundle.asset(entry["licensePath"]) is not None
        for face in entry["files"]:
            asset = bundle.asset(face["path"])
            assert asset is not None
            assert asset.sha256 == face["sha256"]
            assert asset.body.startswith(b"wOF2")
    licences = {entry["family"]: entry["license"] for entry in entries}
    assert licences["Roboto Slab"] == "Apache License 2.0"
    assert {name for name, licence in licences.items() if licence != "SIL Open Font License 1.1"} == {"Roboto Slab"}


def test_the_added_fonts_stay_within_the_size_budget() -> None:
    bundle = load_runtime_bundle(RuntimeVersion.V1_1)
    added = [
        bundle.asset(f"fonts/{face.file}")
        for font in BRAND_FONTS
        if font.family in ADDED_FAMILIES
        for face in font.faces
    ]

    assert sum(len(asset.body) for asset in added if asset is not None) <= ADDED_FONT_BUDGET_BYTES


def test_fonts_css_declares_exactly_the_manifest_faces() -> None:
    stylesheet = v1_1_text("fonts/fonts.css")
    sources = re.findall(r'url\("\./([^"]+)"\)', stylesheet)

    assert sources == [face.file for font in BRAND_FONTS for face in font.faces]
    for font in BRAND_FONTS:
        assert f'font-family: "{font.family}";' in stylesheet


def test_brand_font_lookup_by_key() -> None:
    poppins = brand_font("poppins")

    assert poppins is not None
    assert poppins.family == "Poppins"
    assert poppins.scripts == ("latin", "devanagari")
    assert not poppins.is_variable
    assert brand_font("playfair-display") is None


def test_the_v1_1_runtime_exposes_brand_media_and_templates_without_comments() -> None:
    script = v1_1_text("motionile.js")
    stylesheet = v1_1_text("base.css")

    assert "//" not in script.replace("https://", "")
    assert "/*" not in script
    assert "/*" not in stylesheet
    assert script.isascii()
    for marker in ("__mo_seekMedia", "window.__brand", "window.__media", "logoReveal", "endCard", "frameIndex"):
        assert marker in script
    for token in ("--mo-brand-background", "--mo-font-heading", "--mo-font-body", "--mo-secondary"):
        assert token in stylesheet
    assert "innerHTML" not in script
