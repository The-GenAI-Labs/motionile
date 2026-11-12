import base64
import hashlib
import json
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Annotated, Any, Final, Literal, NamedTuple, Self, get_args
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from pydantic.alias_generators import to_camel

from motionile.engine.render.models import RenderEngineError
from motionile.engine.render.runtime import (
    RuntimeAsset,
    RuntimeBundleError,
    RuntimeVersion,
    is_runtime_authority,
)
from motionile.engine.render.runtime.manifest import (
    LIBRARIES_DIRECTORY,
    MANIFEST_NAME,
    PACKAGE_DIRECTORY,
    sha256_hex,
    write_json_if_changed,
)
from motionile.engine.render.runtime.manifest import (
    main as write_manifests,
)

type LibraryName = Literal["gsap", "d3", "noise", "rough", "katex", "anime", "lottie", "pixi", "three", "canvas2d"]
type LibraryAdapter = Literal["three", "lottie", "anime", "pixi", "canvas2d"]
type LibraryCapability = Literal["webgl"]
type LibraryFileKind = Literal["script", "style", "font"]

LIBRARY_NAMES: Final[frozenset[str]] = frozenset(get_args(LibraryName.__value__))
LIBRARY_RUNTIME: Final = RuntimeVersion.V1_2
LIBRARY_BASE_PATH: Final = f"{LIBRARY_RUNTIME.base_path}{LIBRARIES_DIRECTORY}/"
LIBRARY_BASE_URL: Final = f"{LIBRARY_RUNTIME.base_url}{LIBRARIES_DIRECTORY}/"
INDEX_NAME: Final = "index.json"
SCHEMA_NAME: Final = "manifest.schema.json"
INDEX_URL: Final = f"{LIBRARY_BASE_URL}{INDEX_NAME}"
JSON_SCHEMA_DIALECT: Final = "https://json-schema.org/draft/2020-12/schema"
INDEX_CONTENT_TYPE: Final = "application/json; charset=utf-8"
CONTENT_TYPES: Final[dict[str, str]] = {
    "script": "text/javascript; charset=utf-8",
    "style": "text/css; charset=utf-8",
    "font": "font/woff2",
}
BASELINE_LIBRARIES: Final[tuple[LibraryName, ...]] = ("gsap",)
RUNTIME_PACKAGE: Final = "motionile.engine.render.runtime"
INTEGRITY_ALGORITHM: Final = "sha384"

SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9._-]*"
SOURCE_SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9._@-]*"
SERVED_PATH = rf"^{SEGMENT}(?:/{SEGMENT}){{0,3}}$"
SOURCE_PATH = rf"^{SOURCE_SEGMENT}(?:/{SOURCE_SEGMENT}){{0,6}}$"
SHA384_BASE64 = r"^[A-Za-z0-9+/]{64}$"
SHA512_INTEGRITY = r"^sha512-[A-Za-z0-9+/]{86}==$"
VERSION_PATTERN = r"^[0-9]+(?:\.[0-9]+){0,2}$"
PACKAGE_NAME = r"^[a-z0-9][a-z0-9._-]{0,63}$"
IDENTIFIER = r"^[A-Za-z_$][A-Za-z0-9_$]{0,63}$"
HTTPS_URL = r"^https://[^\s]{1,300}$"
ISO_DATE = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"

type ServedPath = Annotated[str, Field(pattern=SERVED_PATH, max_length=200)]
type SourcePath = Annotated[str, Field(pattern=SOURCE_PATH, max_length=300)]
type Sha384 = Annotated[str, Field(pattern=SHA384_BASE64)]
type Identifier = Annotated[str, Field(pattern=IDENTIFIER)]
type LicenseName = Annotated[str, Field(min_length=1, max_length=80)]
type LicenseUrl = Annotated[str, Field(pattern=HTTPS_URL)]


class LibraryUnknownError(RenderEngineError):
    code = "library_unknown"


class ManifestModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
        extra="forbid",
        frozen=True,
    )


class LibraryPackage(ManifestModel):
    name: Annotated[str, Field(pattern=PACKAGE_NAME)]
    version: Annotated[str, Field(pattern=VERSION_PATTERN)]
    license: LicenseName
    license_url: LicenseUrl
    tarball_sha512: Annotated[str, Field(pattern=SHA512_INTEGRITY)]


class LibraryFile(ManifestModel):
    path: ServedPath
    source: SourcePath
    kind: LibraryFileKind
    content_type: Annotated[str, Field(max_length=64)]
    size: Annotated[int, Field(ge=1, le=16_777_216)]
    sha384: Sha384

    @property
    def integrity(self) -> str:
        return f"{INTEGRITY_ALGORITHM}-{self.sha384}"

    @model_validator(mode="after")
    def content_type_matches_kind(self) -> Self:
        if self.content_type != CONTENT_TYPES[self.kind]:
            raise ValueError(f"{self.path} must be served as {CONTENT_TYPES[self.kind]}")
        return self


class LicenseFile(ManifestModel):
    package: Annotated[str, Field(pattern=PACKAGE_NAME)]
    source: SourcePath
    sha384: Sha384


class LibraryManifest(ManifestModel):
    name: LibraryName
    version: Annotated[str, Field(pattern=VERSION_PATTERN)]
    license: LicenseName
    license_url: LicenseUrl | None
    packages: Annotated[list[LibraryPackage], Field(max_length=32)]
    files: Annotated[list[LibraryFile], Field(max_length=64)]
    license_files: Annotated[list[LicenseFile], Field(max_length=32)]
    global_names: Annotated[list[Identifier], Field(alias="globals", max_length=32)]
    exposed_globals: Annotated[list[Identifier], Field(max_length=8)]
    adapter: LibraryAdapter | None
    capabilities: Annotated[list[LibraryCapability], Field(max_length=4)]
    render_cost_weight: Annotated[int, Field(ge=1, le=100)]
    banned_apis: Annotated[list[Identifier], Field(max_length=64)]
    determinism_notes: Annotated[str, Field(min_length=1, max_length=2000)]
    verified_on: Annotated[str, Field(pattern=ISO_DATE)]
    load_order: Annotated[int, Field(ge=0, le=1000)]

    @property
    def directory(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def base_url(self) -> str:
        return f"{LIBRARY_BASE_URL}{self.directory}/"

    def url(self, file: LibraryFile) -> str:
        return f"{self.base_url}{file.path}"

    @model_validator(mode="after")
    def entries_are_consistent(self) -> Self:
        paths = [file.path for file in self.files]
        if len(set(paths)) != len(paths):
            raise ValueError("File paths must be unique")
        if not set(self.exposed_globals) <= set(self.global_names):
            raise ValueError("Exposed globals must be globals the library defines")
        if len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError("Capabilities must be unique")
        if self.banned_apis != sorted(set(self.banned_apis)):
            raise ValueError("Banned APIs must be unique and sorted")
        packages = {package.name for package in self.packages}
        if not {entry.package for entry in self.license_files} <= packages:
            raise ValueError("Every licence file must belong to a listed package")
        return self


class LibraryTag(NamedTuple):
    url: str
    integrity: str


@dataclass(frozen=True)
class LoadedLibrary:
    manifest: LibraryManifest
    assets: Mapping[str, RuntimeAsset]


def library_manifest_schema() -> dict[str, Any]:
    return {"$schema": JSON_SCHEMA_DIALECT, **LibraryManifest.model_json_schema(by_alias=True)}


def sha384_base64(data: bytes) -> str:
    return base64.b64encode(hashlib.sha384(data).digest()).decode("ascii")


def public_entry(manifest: LibraryManifest) -> dict[str, Any]:
    return {
        "name": manifest.name,
        "version": manifest.version,
        "license": manifest.license,
        "licenseUrl": manifest.license_url,
        "globals": list(manifest.global_names),
        "exposedGlobals": list(manifest.exposed_globals),
        "adapter": manifest.adapter,
        "capabilities": list(manifest.capabilities),
        "renderCostWeight": manifest.render_cost_weight,
        "bannedApis": list(manifest.banned_apis),
        "files": [
            {
                "path": file.path,
                "url": manifest.url(file),
                "kind": file.kind,
                "size": file.size,
                "sha384": file.sha384,
            }
            for file in manifest.files
        ],
    }


def by_load_order(manifests: Iterable[LibraryManifest]) -> list[LibraryManifest]:
    return sorted(manifests, key=lambda manifest: (manifest.load_order, manifest.name))


def build_library_index(manifests: Iterable[LibraryManifest]) -> dict[str, Any]:
    return {
        "runtime": LIBRARY_RUNTIME.value,
        "libraries": [public_entry(manifest) for manifest in by_load_order(manifests)],
    }


class LibraryRegistry:
    def __init__(self, libraries: Mapping[str, LoadedLibrary], index_body: bytes = b"") -> None:
        self._libraries = dict(libraries)
        self._index = RuntimeAsset(
            path=f"{LIBRARIES_DIRECTORY}/{INDEX_NAME}",
            body=index_body,
            content_type=INDEX_CONTENT_TYPE,
            sha256=sha256_hex(index_body),
        )
        self._assets: dict[str, RuntimeAsset] = {
            f"{library.manifest.directory}/{path}": asset
            for library in self._libraries.values()
            for path, asset in library.assets.items()
        }

    def get(self, name: str) -> LibraryManifest:
        library = self._libraries.get(name)
        if library is None:
            raise LibraryUnknownError(f"{name} is not a registry library")
        return library.manifest

    def names(self) -> tuple[LibraryName, ...]:
        return tuple(manifest.name for manifest in by_load_order(self.manifests()))

    def manifests(self) -> tuple[LibraryManifest, ...]:
        return tuple(library.manifest for library in self._libraries.values())

    def ordered(self, names: Iterable[str]) -> tuple[LibraryManifest, ...]:
        return tuple(by_load_order(self.get(name) for name in dict.fromkeys(names)))

    def tags(self, names: Iterable[str], kind: LibraryFileKind) -> tuple[LibraryTag, ...]:
        return tuple(
            LibraryTag(manifest.url(file), file.integrity)
            for manifest in self.ordered(names)
            for file in manifest.files
            if file.kind == kind
        )

    def script_tags(self, names: Iterable[str]) -> tuple[LibraryTag, ...]:
        return self.tags(names, "script")

    def style_tags(self, names: Iterable[str]) -> tuple[LibraryTag, ...]:
        return self.tags(names, "style")

    def weight(self, names: Iterable[str]) -> int:
        return sum(manifest.render_cost_weight for manifest in self.ordered(names))

    def size_bytes(self, names: Iterable[str]) -> int:
        return sum(file.size for manifest in self.ordered(names) for file in manifest.files)

    def capabilities(self, names: Iterable[str]) -> frozenset[LibraryCapability]:
        return frozenset(capability for manifest in self.ordered(names) for capability in manifest.capabilities)

    def exposed_globals(self, names: Iterable[str]) -> frozenset[str]:
        return frozenset(name for manifest in self.ordered(names) for name in manifest.exposed_globals)

    def banned_apis(self, names: Iterable[str]) -> frozenset[str]:
        return frozenset(api for manifest in self.ordered(names) for api in manifest.banned_apis)

    def index(self) -> dict[str, Any]:
        return build_library_index(self.manifests())

    def asset(self, path: str) -> RuntimeAsset | None:
        if path == INDEX_NAME:
            return self._index
        return self._assets.get(path)

    def asset_for_url(self, url: str) -> RuntimeAsset | None:
        if not is_library_url(url):
            return None
        return self.asset(urlsplit(url).path.removeprefix(LIBRARY_BASE_PATH))


def is_library_url(url: str) -> bool:
    return is_runtime_authority(url) and urlsplit(url).path.startswith(LIBRARY_BASE_PATH)


def package_root() -> Traversable:
    return resources.files(RUNTIME_PACKAGE)


def libraries_root() -> Traversable:
    return package_root().joinpath(LIBRARIES_DIRECTORY)


def parse_manifest(text: str, directory: str) -> LibraryManifest:
    try:
        manifest = LibraryManifest.model_validate_json(text)
    except ValidationError as error:
        problems = error.error_count()
        raise RuntimeBundleError(f"The {directory} library manifest is invalid: {problems} errors") from error
    if manifest.directory != directory:
        raise RuntimeBundleError(f"The {directory} library manifest describes {manifest.directory}")
    return manifest


def read_library_manifests(root: Traversable | None = None) -> tuple[LibraryManifest, ...]:
    directory = libraries_root() if root is None else root
    manifests = tuple(
        parse_manifest(entry.joinpath(MANIFEST_NAME).read_text(encoding="utf-8"), entry.name)
        for entry in sorted(directory.iterdir(), key=lambda item: item.name)
        if entry.is_dir() and "@" in entry.name
    )
    names: list[str] = [manifest.name for manifest in manifests]
    if len(set(names)) != len(names) or frozenset(names) != LIBRARY_NAMES:
        raise RuntimeBundleError("The library registry must hold exactly one manifest per registry library")
    return manifests


def verified_body(root: Traversable, source: str, sha384: str, size: int | None = None) -> bytes:
    body = root.joinpath(source).read_bytes()
    if (size is not None and len(body) != size) or sha384_base64(body) != sha384:
        raise RuntimeBundleError(f"Library file {source} does not match its manifest hash")
    return body


def load_library(manifest: LibraryManifest, root: Traversable | None = None) -> LoadedLibrary:
    package = package_root() if root is None else root
    assets: dict[str, RuntimeAsset] = {}
    for file in manifest.files:
        body = verified_body(package, file.source, file.sha384, file.size)
        assets[file.path] = RuntimeAsset(
            path=f"{LIBRARIES_DIRECTORY}/{manifest.directory}/{file.path}",
            body=body,
            content_type=file.content_type,
            sha256=sha256_hex(body),
        )
    for license_file in manifest.license_files:
        verified_body(package, license_file.source, license_file.sha384)
    return LoadedLibrary(manifest=manifest, assets=assets)


def verified_index(manifests: Sequence[LibraryManifest], root: Traversable) -> bytes:
    body = root.joinpath(INDEX_NAME).read_bytes()
    if json.loads(body) != build_library_index(manifests):
        raise RuntimeBundleError("The library index does not match the library manifests")
    return body


@lru_cache(maxsize=1)
def load_library_registry() -> LibraryRegistry:
    manifests = read_library_manifests()
    libraries = {manifest.name: load_library(manifest) for manifest in manifests}
    return LibraryRegistry(libraries, verified_index(manifests, libraries_root()))


def write_library_index(directory: Path = PACKAGE_DIRECTORY) -> Path:
    root = directory / LIBRARIES_DIRECTORY
    manifests = [
        parse_manifest(path.read_text(encoding="utf-8"), path.parent.name)
        for path in sorted(root.glob(f"*@*/{MANIFEST_NAME}"))
    ]
    return write_json_if_changed(root / INDEX_NAME, build_library_index(manifests))


def write_library_schema(directory: Path = PACKAGE_DIRECTORY) -> Path:
    return write_json_if_changed(directory / LIBRARIES_DIRECTORY / SCHEMA_NAME, library_manifest_schema())


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    status = write_manifests(arguments)
    if not arguments:
        written = (write_library_schema(), write_library_index())
        sys.stdout.write("".join(f"{target}\n" for target in written))
    return status
