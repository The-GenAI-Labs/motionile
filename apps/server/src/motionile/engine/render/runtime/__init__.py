import json
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any, Protocol, cast
from urllib.parse import urlsplit

from motionile.engine.render.models import RenderEngineError
from motionile.engine.render.runtime.manifest import (
    MANIFEST_NAME,
    RUNTIME_V1_1,
    RUNTIME_V1_2,
    RUNTIME_VERSION,
    VERSION_DIRECTORIES,
    sha256_hex,
)

RUNTIME_ORIGIN = "https://runtime.motionile.local"
RUNTIME_HOST = "runtime.motionile.local"
RUNTIME_BASE_PATH = f"/{RUNTIME_VERSION}/"
RUNTIME_BASE_URL = f"{RUNTIME_ORIGIN}{RUNTIME_BASE_PATH}"
RUNTIME_V1_1_BASE_PATH = f"/{RUNTIME_V1_1}/"
RUNTIME_V1_1_BASE_URL = f"{RUNTIME_ORIGIN}{RUNTIME_V1_1_BASE_PATH}"
RUNTIME_V1_2_BASE_PATH = f"/{RUNTIME_V1_2}/"
RUNTIME_V1_2_BASE_URL = f"{RUNTIME_ORIGIN}{RUNTIME_V1_2_BASE_PATH}"
ASSET_BASE_PATH = "/assets/"
ASSET_BASE_URL = f"{RUNTIME_ORIGIN}{ASSET_BASE_PATH}"
COMPOSITION_PATH = "/composition.html"
COMPOSITION_URL = f"{RUNTIME_ORIGIN}{COMPOSITION_PATH}"
FONT_EXTENSION = ".woff2"
CACHE_CONTROL = "public, max-age=31536000, immutable"


class RuntimeVersion(StrEnum):
    V1 = RUNTIME_VERSION
    V1_1 = RUNTIME_V1_1
    V1_2 = RUNTIME_V1_2

    @property
    def base_path(self) -> str:
        return f"/{self.value}/"

    @property
    def base_url(self) -> str:
        return f"{RUNTIME_ORIGIN}{self.base_path}"

    @property
    def contract(self) -> str:
        return f"runtime@{self.value.removeprefix('v')}"

    @property
    def directory(self) -> str:
        return VERSION_DIRECTORIES[self.value]

    @property
    def sources_from_package_root(self) -> bool:
        return self is not RuntimeVersion.V1


RUNTIME_BASE_PATHS: tuple[str, ...] = tuple(version.base_path for version in RuntimeVersion)


class RuntimeBundleError(RenderEngineError):
    code = "runtime_bundle_invalid"


@dataclass(frozen=True)
class RuntimeAsset:
    path: str
    body: bytes
    content_type: str
    sha256: str

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Content-Type": self.content_type,
            "Cache-Control": CACHE_CONTROL,
            "ETag": f'"{self.sha256}"',
            "Access-Control-Allow-Origin": "*",
            "Cross-Origin-Resource-Policy": "cross-origin",
            "X-Content-Type-Options": "nosniff",
        }


class RuntimeAssetSource(Protocol):
    def asset_for_url(self, url: str) -> RuntimeAsset | None: ...


def is_runtime_authority(url: str) -> bool:
    parts = urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        return False
    return parts.scheme == "https" and parts.hostname == RUNTIME_HOST and port in (None, 443)


class RuntimeBundle:
    def __init__(
        self,
        assets: Mapping[str, RuntimeAsset],
        manifest: Mapping[str, Any],
        version: RuntimeVersion = RuntimeVersion.V1,
    ) -> None:
        self._assets = dict(assets)
        self.manifest = dict(manifest)
        self._version = version

    @property
    def version(self) -> str:
        return self._version.value

    @property
    def runtime_version(self) -> RuntimeVersion:
        return self._version

    @property
    def paths(self) -> tuple[str, ...]:
        return tuple(sorted(self._assets))

    def asset(self, path: str) -> RuntimeAsset | None:
        return self._assets.get(path)

    def asset_for_url(self, url: str) -> RuntimeAsset | None:
        if not is_runtime_authority(url):
            return None
        path = urlsplit(url).path
        base = self._version.base_path
        if not path.startswith(base):
            return None
        return self._assets.get(path.removeprefix(base))

    def font_assets(self) -> tuple[RuntimeAsset, ...]:
        return tuple(asset for asset in self._assets.values() if asset.path.endswith(FONT_EXTENSION))

    def write_fonts(self, directory: Path) -> tuple[Path, ...]:
        directory.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        for asset in self.font_assets():
            target = directory / Path(asset.path).name
            target.write_bytes(asset.body)
            written.append(target)
        return tuple(written)


class RuntimeCatalog:
    def __init__(
        self,
        bundles: Mapping[RuntimeVersion, RuntimeBundle],
        libraries: RuntimeAssetSource | None = None,
    ) -> None:
        self._bundles = dict(bundles)
        self._libraries = libraries

    @property
    def versions(self) -> tuple[RuntimeVersion, ...]:
        return tuple(self._bundles)

    def bundle(self, version: RuntimeVersion) -> RuntimeBundle:
        return self._bundles[version]

    def asset_for_url(self, url: str) -> RuntimeAsset | None:
        for bundle in self._bundles.values():
            asset = bundle.asset_for_url(url)
            if asset is not None:
                return asset
        return None if self._libraries is None else self._libraries.asset_for_url(url)


def version_root(version: RuntimeVersion) -> Traversable:
    return resources.files(__name__).joinpath(version.directory)


def source_root(version: RuntimeVersion) -> Traversable:
    package = resources.files(__name__)
    return package if version.sources_from_package_root else package.joinpath(version.directory)


def read_manifest(version: RuntimeVersion = RuntimeVersion.V1) -> Mapping[str, Any]:
    raw = json.loads(version_root(version).joinpath(MANIFEST_NAME).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise RuntimeBundleError("The runtime manifest is not an object")
    return cast("Mapping[str, Any]", raw)


def load_assets(manifest: Mapping[str, Any], version: RuntimeVersion = RuntimeVersion.V1) -> dict[str, RuntimeAsset]:
    root = source_root(version)
    assets: dict[str, RuntimeAsset] = {}
    for entry in cast("list[Mapping[str, Any]]", manifest["files"]):
        path = str(entry["path"])
        body = root.joinpath(str(entry["source"])).read_bytes()
        digest = sha256_hex(body)
        if digest != entry["sha256"]:
            raise RuntimeBundleError(f"Runtime file {path} does not match its manifest hash")
        assets[path] = RuntimeAsset(path=path, body=body, content_type=str(entry["contentType"]), sha256=digest)
    return assets


@lru_cache(maxsize=len(RuntimeVersion))
def load_runtime_bundle(version: RuntimeVersion = RuntimeVersion.V1) -> RuntimeBundle:
    manifest = read_manifest(version)
    if manifest.get("runtime") != version.value:
        raise RuntimeBundleError(f"The {version.value} manifest describes another runtime")
    return RuntimeBundle(load_assets(manifest, version), manifest, version)


@lru_cache(maxsize=1)
def load_runtime_catalog() -> RuntimeCatalog:
    from motionile.engine.render.runtime.libraries import load_library_registry  # noqa: PLC0415

    bundles = {version: load_runtime_bundle(version) for version in RuntimeVersion}
    return RuntimeCatalog(bundles, load_library_registry())


def runtime_version_of_path(path: str) -> RuntimeVersion | None:
    for version in RuntimeVersion:
        if path.startswith(version.base_path):
            return version
    return None
