import json
from typing import Any

import pytest

from motionile.modules.brand.font_catalog import (
    CATALOG,
    CatalogFont,
    FontManifestError,
    manifest_path,
    parse_manifest,
    seed_rows,
)

FORBIDDEN_FAMILIES = {"Playfair Display", "Lora", "Merriweather", "DM Serif Display"}


def component(font: CatalogFont, **extra: Any) -> dict[str, Any]:
    package = "@fontsource" if font.key in {"poppins", "mukta", "hind", "bebas-neue"} else "@fontsource-variable"
    return {
        "name": font.family,
        "package": f"{package}/{font.key}",
        "version": "5.3.0",
        "license": "SIL Open Font License 1.1",
        "licenseUrl": "https://openfontlicense.org",
        **extra,
    }


def files_for(font: CatalogFont) -> list[dict[str, Any]]:
    return [{"path": f"fonts/{font.key}-{script}-wght-normal.woff2", "size": 1} for script in font.scripts]


def manifest(fonts: tuple[CatalogFont, ...] = CATALOG, **overrides: Any) -> str:
    document: dict[str, Any] = {
        "runtime": "v1.1",
        "components": [component(font) for font in fonts],
        "files": [item for font in fonts for item in files_for(font)],
    }
    return json.dumps(document | overrides)


def test_the_catalog_is_the_curated_library_without_reserved_names() -> None:
    families = {font.family for font in CATALOG}
    assert len(CATALOG) == 19
    assert families.isdisjoint(FORBIDDEN_FAMILIES)
    assert len({font.key for font in CATALOG}) == len(CATALOG)
    devanagari = {font.family for font in CATALOG if "devanagari" in font.scripts}
    assert devanagari == {
        "Poppins",
        "Mukta",
        "Hind",
        "Baloo 2",
        "Anek Devanagari",
        "Noto Serif Devanagari",
        "Teko",
    }


def test_rows_take_licence_and_source_records_from_the_manifest() -> None:
    rows = seed_rows(parse_manifest(manifest()))
    assert [row.key for row in rows] == [font.key for font in CATALOG]
    poppins = next(row for row in rows if row.key == "poppins")
    assert poppins.source_package == "@fontsource/poppins"
    assert poppins.scripts == ["latin", "devanagari"]
    assert poppins.weights == [400, 500, 600, 700]
    assert poppins.is_enabled
    assert [row.sort_order for row in rows[:3]] == [0, 10, 20]


def test_a_reserved_font_name_disables_the_font() -> None:
    document = json.loads(manifest())
    document["components"][0]["reservedFontName"] = "Inter"
    rows = seed_rows(parse_manifest(json.dumps(document)))
    assert rows[0].reserved_font_name == "Inter"
    assert not rows[0].is_enabled


def test_a_family_missing_from_the_manifest_fails_the_seed() -> None:
    with pytest.raises(FontManifestError, match="Inter"):
        seed_rows(parse_manifest(manifest(CATALOG[1:])))


def test_a_claimed_script_without_a_bundled_file_fails_the_seed() -> None:
    document = json.loads(manifest())
    document["files"] = [
        item for item in document["files"] if item["path"] != "fonts/mukta-devanagari-wght-normal.woff2"
    ]
    with pytest.raises(FontManifestError, match="Mukta claims the devanagari script"):
        seed_rows(parse_manifest(json.dumps(document)))


def test_an_invalid_manifest_is_reported() -> None:
    with pytest.raises(FontManifestError):
        parse_manifest("{not json")
    with pytest.raises(FontManifestError):
        parse_manifest(json.dumps({"runtime": "v1.1", "components": [{"name": "x"}], "files": []}))


def test_the_manifest_lives_in_the_runtime_1_1_directory() -> None:
    path = manifest_path()
    assert path.name == "manifest.json"
    assert path.parent.name == "v1_1"


def test_the_bundled_runtime_manifest_seeds_every_catalog_font() -> None:
    rows = seed_rows(parse_manifest(manifest_path().read_text(encoding="utf-8")))
    by_key = {row.key: row for row in rows}
    assert set(by_key) == {font.key for font in CATALOG}
    assert by_key["roboto-slab"].license_name == "Apache License 2.0"
    assert by_key["noto-serif-devanagari"].scripts == ["latin", "devanagari"]
    assert all(row.is_enabled and row.reserved_font_name is None for row in rows)
