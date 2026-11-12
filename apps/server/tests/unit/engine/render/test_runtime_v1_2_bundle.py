import hashlib
import json
from importlib import resources
from pathlib import Path

from motionile.engine.render.runtime import (
    RUNTIME_BASE_PATHS,
    RUNTIME_V1_2_BASE_URL,
    RuntimeVersion,
    load_runtime_bundle,
    read_manifest,
    runtime_version_of_path,
)
from motionile.engine.render.runtime.libraries import load_library_registry, package_root, read_library_manifests
from motionile.engine.render.runtime.manifest import (
    V1_2_DIRECTORY,
    build_manifest,
    build_manifest_v1_1,
    build_manifest_v1_2,
    v1_2_served_files,
    write_json_if_changed,
)

RUNTIME_PACKAGE = "motionile.engine.render.runtime"
SHARED_WITH_V1_1 = ("fonts/fonts.css", "fonts/inter-latin-wght-normal.woff2", "fonts/geist-latin-wght-normal.woff2")


def test_v1_2_has_its_own_path_contract_and_directory() -> None:
    assert RuntimeVersion.V1_2.base_path == "/v1.2/"
    assert RuntimeVersion.V1_2.contract == "runtime@1.2"
    assert RuntimeVersion.V1_2.directory == "v1_2"
    assert RuntimeVersion.V1_1.directory == "v1_1"
    assert RuntimeVersion.V1.directory == "v1"
    assert RuntimeVersion.V1_2.sources_from_package_root
    assert RUNTIME_V1_2_BASE_URL == "https://runtime.motionile.local/v1.2/"
    assert RUNTIME_BASE_PATHS == ("/v1/", "/v1.1/", "/v1.2/")
    assert runtime_version_of_path("/v1.2/libraries/index.json") is RuntimeVersion.V1_2
    assert runtime_version_of_path("/v1.1/base.css") is RuntimeVersion.V1_1


def test_the_committed_v1_2_manifest_equals_a_fresh_build() -> None:
    committed = json.loads(
        resources.files(RUNTIME_PACKAGE).joinpath(V1_2_DIRECTORY, "manifest.json").read_text(encoding="utf-8")
    )

    assert committed == build_manifest_v1_2()
    assert load_runtime_bundle(RuntimeVersion.V1_2).version == "v1.2"


def test_the_v1_and_v1_1_manifests_are_unchanged_by_v1_2() -> None:
    assert read_manifest(RuntimeVersion.V1) == build_manifest()
    assert read_manifest(RuntimeVersion.V1_1) == build_manifest_v1_1()


def test_v1_2_reuses_the_v1_1_fonts_byte_for_byte() -> None:
    v1_1 = load_runtime_bundle(RuntimeVersion.V1_1)
    v1_2 = load_runtime_bundle(RuntimeVersion.V1_2)

    for path in SHARED_WITH_V1_1:
        first, second = v1_1.asset(path), v1_2.asset(path)
        assert first is not None
        assert second is not None
        assert first.sha256 == second.sha256
    assert {asset.path for asset in v1_2.font_assets()} == {asset.path for asset in v1_1.font_assets()}


def test_v1_2_serves_gsap_and_libraries_only_through_the_registry() -> None:
    paths = load_runtime_bundle(RuntimeVersion.V1_2).paths

    assert not [path for path in paths if path.startswith(("gsap/", "libraries/"))]
    assert "base.css" in paths
    assert "motionile.js" in paths


def test_the_v1_2_manifest_pins_every_library_manifest() -> None:
    manifest = read_manifest(RuntimeVersion.V1_2)
    root = package_root()

    assert sorted(entry["name"] for entry in manifest["libraries"]) == sorted(load_library_registry().names())
    for entry in manifest["libraries"]:
        body = root.joinpath(entry["manifest"]).read_bytes()
        assert hashlib.sha256(body).hexdigest() == entry["sha256"]
        assert entry["manifest"] == f"libraries/{entry['name']}@{entry['version']}/manifest.json"


def test_the_v1_2_licence_list_covers_every_library_package() -> None:
    manifest = read_manifest(RuntimeVersion.V1_2)
    listed = {component["package"]: component for component in manifest["components"]}

    for library in read_library_manifests():
        for package in library.packages:
            assert listed[package.name]["version"] == package.version
            assert listed[package.name]["license"] == package.license


def test_v1_2_lists_authored_and_component_files_only_when_present(tmp_path: Path) -> None:
    bare = {served.path for served in v1_2_served_files(tmp_path)}
    components = tmp_path / V1_2_DIRECTORY / "components"
    components.mkdir(parents=True)
    (tmp_path / V1_2_DIRECTORY / "motionile.js").write_text("x", encoding="utf-8")
    (components / "text.js").write_text("x", encoding="utf-8")
    (components / "data.js").write_text("x", encoding="utf-8")
    (components / "catalog.json").write_text("{}", encoding="utf-8")
    (components / "notes.txt").write_text("x", encoding="utf-8")

    served = {item.path: item for item in v1_2_served_files(tmp_path)}

    assert "motionile.js" not in bare
    assert "fonts/fonts.css" in bare
    assert not [path for path in bare if path.startswith("components/")]
    assert {"motionile.js", "components/data.js", "components/text.js", "components/catalog.json"} <= set(served)
    assert "components/notes.txt" not in served
    assert "base.css" not in served
    assert served["components/catalog.json"].content_type.startswith("application/json")
    assert served["components/text.js"].source == "v1_2/components/text.js"


def test_write_json_if_changed_keeps_an_equivalent_formatted_file(tmp_path: Path) -> None:
    target = tmp_path / "manifest.json"
    formatted = '{\n  "runtime": "v1.2",\n  "files": ["a", "b"]\n}\n'
    target.write_text(formatted, encoding="utf-8")

    write_json_if_changed(target, {"runtime": "v1.2", "files": ["a", "b"]})
    unchanged = target.read_text(encoding="utf-8")
    write_json_if_changed(target, {"runtime": "v1.2", "files": ["a"]})

    assert unchanged == formatted
    assert json.loads(target.read_text(encoding="utf-8")) == {"runtime": "v1.2", "files": ["a"]}
