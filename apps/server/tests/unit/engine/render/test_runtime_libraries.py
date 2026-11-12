import json
import re
import shutil
from pathlib import Path

import pytest

from motionile.engine.render.runtime import (
    RuntimeBundleError,
    RuntimeVersion,
    load_runtime_bundle,
    load_runtime_catalog,
)
from motionile.engine.render.runtime.libraries import (
    BASELINE_LIBRARIES,
    INDEX_URL,
    LIBRARY_BASE_URL,
    LIBRARY_NAMES,
    LibraryManifest,
    LibraryUnknownError,
    build_library_index,
    is_library_url,
    libraries_root,
    library_manifest_schema,
    load_library,
    load_library_registry,
    package_root,
    parse_manifest,
    read_library_manifests,
    sha384_base64,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[6]
VENDOR_PACKAGE = REPOSITORY_ROOT / "packages" / "runtime-vendor" / "package.json"
TOOLING_PACKAGES = {"@motionile/config", "esbuild", "eslint", "prettier"}
LOAD_ORDER = ("gsap", "d3", "noise", "rough", "katex", "anime", "lottie", "pixi", "three", "canvas2d")
INITIAL_WEIGHTS = {
    "gsap": 1,
    "canvas2d": 2,
    "d3": 1,
    "katex": 1,
    "rough": 1,
    "noise": 1,
    "anime": 1,
    "lottie": 2,
    "pixi": 4,
    "three": 6,
}
ADAPTERS = {
    "gsap": None,
    "d3": None,
    "noise": None,
    "rough": None,
    "katex": None,
    "anime": "anime",
    "lottie": "lottie",
    "pixi": "pixi",
    "three": "three",
    "canvas2d": "canvas2d",
}
VERSIONS = {
    "gsap": "3.15.0",
    "three": "0.186.1",
    "lottie": "5.13.0",
    "anime": "4.5.0",
    "pixi": "8.22.0",
    "d3": "1.0.0",
    "katex": "0.19.1",
    "rough": "4.6.6",
    "noise": "4.0.3",
    "canvas2d": "1",
}
PUBLIC_FIELDS = {
    "name",
    "version",
    "license",
    "licenseUrl",
    "globals",
    "exposedGlobals",
    "adapter",
    "capabilities",
    "renderCostWeight",
    "bannedApis",
    "files",
}
FONT_URL = re.compile(r"url\(([^)]+)\)")


def manifests_by_name() -> dict[str, LibraryManifest]:
    return {manifest.name: manifest for manifest in read_library_manifests()}


def library_url(path: str) -> str:
    return f"{LIBRARY_BASE_URL}{path}"


def test_the_registry_holds_every_library_once_in_load_order() -> None:
    registry = load_library_registry()

    assert registry.names() == LOAD_ORDER
    assert frozenset(LOAD_ORDER) == LIBRARY_NAMES
    assert BASELINE_LIBRARIES == ("gsap",)
    assert {manifest.name: manifest.version for manifest in registry.manifests()} == VERSIONS


def test_every_library_file_and_licence_matches_its_manifest_hash() -> None:
    root = package_root()

    for manifest in read_library_manifests():
        for file in manifest.files:
            body = root.joinpath(file.source).read_bytes()
            assert len(body) == file.size, file.source
            assert sha384_base64(body) == file.sha384, file.source
        for license_file in manifest.license_files:
            assert sha384_base64(root.joinpath(license_file.source).read_bytes()) == license_file.sha384


def test_every_npm_backed_library_records_licences_and_tarball_integrity() -> None:
    for manifest in read_library_manifests():
        assert manifest.verified_on == "2026-11-08"
        assert manifest.license
        assert manifest.determinism_notes
        if manifest.name == "canvas2d":
            assert manifest.packages == []
            assert manifest.files == []
            continue
        assert manifest.packages
        assert manifest.license_files
        assert {entry.package for entry in manifest.license_files} == {package.name for package in manifest.packages}
        for package in manifest.packages:
            assert package.tarball_sha512.startswith("sha512-")
            assert package.license_url.startswith("https://")


def test_the_committed_schema_equals_the_model_export() -> None:
    committed = json.loads(libraries_root().joinpath("manifest.schema.json").read_text(encoding="utf-8"))

    assert committed == library_manifest_schema()
    assert committed["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert committed["additionalProperties"] is False


def test_the_committed_index_equals_a_fresh_build_and_holds_public_fields_only() -> None:
    committed = json.loads(libraries_root().joinpath("index.json").read_text(encoding="utf-8"))

    assert committed == build_library_index(read_library_manifests())
    assert committed["runtime"] == "v1.2"
    assert [entry["name"] for entry in committed["libraries"]] == list(LOAD_ORDER)
    for entry in committed["libraries"]:
        assert set(entry) == PUBLIC_FIELDS
        for file in entry["files"]:
            assert set(file) == {"path", "url", "kind", "size", "sha384"}
            assert file["url"].startswith(LIBRARY_BASE_URL)


def test_weights_adapters_and_capabilities_follow_the_design() -> None:
    manifests = manifests_by_name()

    assert {name: manifest.render_cost_weight for name, manifest in manifests.items()} == INITIAL_WEIGHTS
    assert {name: manifest.adapter for name, manifest in manifests.items()} == ADAPTERS
    assert {name for name, manifest in manifests.items() if "webgl" in manifest.capabilities} == {"three", "pixi"}
    assert manifests["lottie"].exposed_globals == []
    assert manifests["noise"].exposed_globals == []
    assert manifests["three"].exposed_globals == ["THREE"]
    assert manifests["noise"].global_names == ["MotionileNoise"]
    assert {"setAnimationLoop", "Clock", "Timer", "setDRACOLoader"} <= set(manifests["three"].banned_apis)
    assert {"timer", "transition", "shuffle"} <= set(manifests["d3"].banned_apis)
    assert "useWebWorker" in manifests["lottie"].banned_apis
    assert "newSeed" in manifests["rough"].banned_apis


def test_package_json_pins_equal_the_manifest_package_versions() -> None:
    pins: dict[str, str] = json.loads(VENDOR_PACKAGE.read_text(encoding="utf-8"))["devDependencies"]
    recorded = {package.name: package.version for manifest in read_library_manifests() for package in manifest.packages}

    assert recorded
    assert {name: version for name, version in pins.items() if name not in TOOLING_PACKAGES} == recorded
    assert pins["esbuild"] == "0.28.2"
    assert all(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", pins[name]) for name in recorded)


def test_gsap_is_served_from_the_runtime_v1_vendor_bytes() -> None:
    gsap = manifests_by_name()["gsap"]
    registry = load_library_registry()
    v1 = load_runtime_bundle(RuntimeVersion.V1).asset("gsap/gsap.min.js")
    served = registry.asset("gsap@3.15.0/gsap.min.js")

    assert [file.source for file in gsap.files] == ["v1/vendor/gsap/gsap.min.js"]
    assert v1 is not None
    assert served is not None
    assert served.body == v1.body


def test_vendored_text_files_have_no_carriage_returns_or_source_map_references() -> None:
    root = package_root()

    for manifest in read_library_manifests():
        for file in manifest.files:
            if file.kind == "font":
                continue
            body = root.joinpath(file.source).read_bytes()
            assert b"\r" not in body, file.source
            assert b"sourceMappingURL" not in body, file.source


def test_the_katex_stylesheet_references_only_its_shipped_woff2_fonts() -> None:
    katex = manifests_by_name()["katex"]
    stylesheet = next(file for file in katex.files if file.kind == "style")
    fonts = {file.path for file in katex.files if file.kind == "font"}
    referenced = set(FONT_URL.findall(package_root().joinpath(stylesheet.source).read_text(encoding="utf-8")))

    assert fonts
    assert referenced == fonts
    assert all(path.startswith("fonts/") and path.endswith(".woff2") for path in referenced)


def test_script_and_style_tags_follow_load_order_with_integrity() -> None:
    registry = load_library_registry()
    three = registry.get("three")

    scripts = registry.script_tags(["three", "gsap", "three", "d3"])

    assert [tag.url for tag in scripts] == [
        library_url("gsap@3.15.0/gsap.min.js"),
        library_url("d3@1.0.0/d3.min.js"),
        library_url("three@0.186.1/three.min.js"),
    ]
    assert scripts[2].integrity == f"sha384-{three.files[0].sha384}"
    assert [tag.url for tag in registry.style_tags(["three", "katex"])] == [library_url("katex@0.19.1/katex.min.css")]
    assert registry.script_tags(["canvas2d"]) == ()


def test_pixi_loads_its_eval_free_polyfill_right_after_the_global_build() -> None:
    registry = load_library_registry()
    pixi = registry.get("pixi")
    polyfill = next(file for file in pixi.files if file.path == "unsafe-eval.min.js")
    body = package_root().joinpath(polyfill.source).read_text(encoding="utf-8")

    assert [tag.url for tag in registry.script_tags(["pixi"])] == [
        library_url("pixi@8.22.0/pixi.min.js"),
        library_url("pixi@8.22.0/unsafe-eval.min.js"),
    ]
    assert body.startswith("/*!\n * PixiJS - v8.22.0")
    assert "this.PIXI=this.PIXI||{}" in body
    assert body.rstrip().endswith("Object.assign(this.PIXI,unsafe_eval_js);")
    assert "unsafe_eval_js" in pixi.global_names


def test_budget_helpers_sum_weights_sizes_and_capabilities() -> None:
    registry = load_library_registry()
    three = registry.get("three")

    assert registry.weight(["three", "pixi", "three"]) == 10
    assert registry.weight([]) == 0
    assert registry.size_bytes(["three"]) == sum(file.size for file in three.files)
    assert registry.capabilities(["d3", "katex"]) == frozenset()
    assert registry.capabilities(["d3", "pixi"]) == frozenset({"webgl"})
    assert registry.exposed_globals(["three", "lottie", "d3"]) == frozenset({"THREE", "d3"})
    assert "setAnimationLoop" in registry.banned_apis(["three"])
    assert "setAnimationLoop" not in registry.banned_apis(["d3"])


@pytest.mark.parametrize("name", ["react", "jquery", "THREE", "three@0.186.1"])
def test_an_unknown_library_is_refused_with_library_unknown(name: str) -> None:
    registry = load_library_registry()

    with pytest.raises(LibraryUnknownError) as raised:
        registry.ordered(["gsap", name])

    assert raised.value.code == "library_unknown"


@pytest.mark.parametrize(
    "path",
    [
        "three@0.186.1/three.min.js",
        "katex@0.19.1/katex.min.css",
        "katex@0.19.1/fonts/KaTeX_Main-Regular.woff2",
        "gsap@3.15.0/gsap.min.js",
        "index.json",
    ],
)
def test_the_catalog_serves_library_files_with_runtime_headers(path: str) -> None:
    url = library_url(path)
    asset = load_runtime_catalog().asset_for_url(url)
    plain = load_runtime_bundle(RuntimeVersion.V1).asset("base.css")

    assert asset is not None
    assert plain is not None
    assert asset.path == f"libraries/{path}"
    assert set(asset.headers) == set(plain.headers)
    assert asset.headers["Cache-Control"] == plain.headers["Cache-Control"]
    assert asset.headers["X-Content-Type-Options"] == "nosniff"
    assert asset.headers["ETag"] == f'"{asset.sha256}"'
    assert is_library_url(url)


def test_served_library_bytes_match_their_integrity_attribute() -> None:
    registry = load_library_registry()
    catalog = load_runtime_catalog()

    for name in registry.names():
        for tag in (*registry.script_tags([name]), *registry.style_tags([name])):
            asset = catalog.asset_for_url(tag.url)
            assert asset is not None
            assert f"sha384-{sha384_base64(asset.body)}" == tag.integrity
    index = catalog.asset_for_url(INDEX_URL)
    assert index is not None
    assert json.loads(index.body) == registry.index()


@pytest.mark.parametrize(
    "url",
    [
        library_url("three@0.186.1/vendor/three.min.js"),
        library_url("three@0.186.1/manifest.json"),
        library_url("three@0.186.1/LICENSE"),
        library_url("three@0.187.0/three.min.js"),
        library_url("three%400.186.1/three.min.js"),
        library_url("react@19.0.0/react.min.js"),
        library_url("../motionile.js"),
        library_url("manifest.schema.json"),
        library_url(""),
    ],
)
def test_the_catalog_refuses_unknown_library_paths(url: str) -> None:
    assert load_runtime_catalog().asset_for_url(url) is None
    assert is_library_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://runtime.motionile.local/v1.1/libraries/three@0.186.1/three.min.js",
        "https://runtime.motionile.local/libraries/three@0.186.1/three.min.js",
        "http://runtime.motionile.local/v1.2/libraries/three@0.186.1/three.min.js",
        "https://runtime.motionile.local:8443/v1.2/libraries/three@0.186.1/three.min.js",
        "https://cdn.example.test/v1.2/libraries/three@0.186.1/three.min.js",
    ],
)
def test_library_files_are_served_only_from_the_v1_2_runtime_origin(url: str) -> None:
    assert load_runtime_catalog().asset_for_url(url) is None
    assert not is_library_url(url)


def copied_library(tmp_path: Path, name: str) -> tuple[LibraryManifest, Path]:
    manifest = manifests_by_name()[name]
    source_root = Path(str(package_root()))
    for source in [file.source for file in manifest.files] + [entry.source for entry in manifest.license_files]:
        target = tmp_path / source
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source_root / source, target)
    return manifest, tmp_path


def test_a_copied_library_loads_from_another_root(tmp_path: Path) -> None:
    manifest, root = copied_library(tmp_path, "rough")

    loaded = load_library(manifest, root)

    assert set(loaded.assets) == {"rough.js"}


def test_tampered_library_bytes_are_refused_as_runtime_bundle_invalid(tmp_path: Path) -> None:
    manifest, root = copied_library(tmp_path, "rough")
    target = root / manifest.files[0].source
    body = bytearray(target.read_bytes())
    body[100] ^= 0x01
    target.write_bytes(bytes(body))

    with pytest.raises(RuntimeBundleError) as raised:
        load_library(manifest, root)

    assert raised.value.code == "runtime_bundle_invalid"


def test_a_tampered_licence_file_is_refused(tmp_path: Path) -> None:
    manifest, root = copied_library(tmp_path, "rough")
    (root / manifest.license_files[0].source).write_text("changed", encoding="utf-8")

    with pytest.raises(RuntimeBundleError, match="does not match"):
        load_library(manifest, root)


def test_a_manifest_hash_that_does_not_match_the_bytes_is_refused() -> None:
    manifest = manifests_by_name()["rough"]
    file = manifest.files[0].model_copy(update={"sha384": "A" * 64})
    tampered = manifest.model_copy(update={"files": [file]})

    with pytest.raises(RuntimeBundleError, match="does not match"):
        load_library(tampered)


def test_an_invalid_or_misplaced_manifest_is_refused() -> None:
    text = libraries_root().joinpath("rough@4.6.6", "manifest.json").read_text(encoding="utf-8")
    widened = json.dumps({**json.loads(text), "remoteUrl": "https://cdn.example.test/rough.js"})

    assert parse_manifest(text, "rough@4.6.6").name == "rough"
    with pytest.raises(RuntimeBundleError, match="describes"):
        parse_manifest(text, "rough@4.6.7")
    with pytest.raises(RuntimeBundleError, match="invalid"):
        parse_manifest(widened, "rough@4.6.6")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source", "../../../etc/passwd"),
        ("source", "/etc/passwd"),
        ("path", "../escape.js"),
        ("contentType", "text/html; charset=utf-8"),
        ("sha384", "not-a-hash"),
    ],
)
def test_manifest_file_entries_reject_unsafe_values(field: str, value: str) -> None:
    raw = json.loads(libraries_root().joinpath("rough@4.6.6", "manifest.json").read_text(encoding="utf-8"))
    raw["files"][0][field] = value

    with pytest.raises(RuntimeBundleError):
        parse_manifest(json.dumps(raw), "rough@4.6.6")
