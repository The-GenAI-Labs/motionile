import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from urllib.parse import unquote, urlsplit

from motionile.engine.render.runtime import RUNTIME_HOST
from motionile.engine.render.runtime.libraries import (
    BASELINE_LIBRARIES,
    LIBRARY_BASE_PATH,
    LIBRARY_BASE_URL,
    LibraryRegistry,
    load_library_registry,
)

INTEGRITY_PREFIX = "sha384-"
WEBGL_CAPABILITY = "webgl"
SCRIPT_KIND = "script"
STYLE_KIND = "style"
ALWAYS_LOADED: frozenset[str] = frozenset(BASELINE_LIBRARIES)
CANVAS_ADAPTERS = frozenset({"three", "pixi", "canvas2d"})
LIBRARY_URL_PATTERN = re.compile(
    r"https://runtime\.motionile\.local(?::443)?/v1\.2/libraries/([a-z][a-z0-9]{0,23})@[^/\"'\s]+/"
)


@dataclass(frozen=True, slots=True)
class LibraryFileRule:
    path: str
    url: str
    sha384: str
    kind: str
    size: int

    @property
    def integrity(self) -> str:
        return f"{INTEGRITY_PREFIX}{self.sha384}"


@dataclass(frozen=True, slots=True)
class LibraryRule:
    name: str
    version: str
    weight: int
    load_order: int
    adapter: str | None = None
    globals: frozenset[str] = frozenset()
    exposed_globals: frozenset[str] = frozenset()
    banned_apis: frozenset[str] = frozenset()
    capabilities: frozenset[str] = frozenset()
    files: tuple[LibraryFileRule, ...] = ()

    @property
    def webgl(self) -> bool:
        return WEBGL_CAPABILITY in self.capabilities

    @property
    def size(self) -> int:
        return sum(item.size for item in self.files)

    @property
    def draws_on_canvas(self) -> bool:
        return self.adapter in CANVAS_ADAPTERS

    @property
    def directory(self) -> str:
        return f"{self.name}@{self.version}"


def library_file_url(name: str, version: str, path: str) -> str:
    return f"{LIBRARY_BASE_URL}{name}@{version}/{path}"


def library_path_of(url: str) -> str | None:
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "https" or parts.hostname != RUNTIME_HOST or port not in (None, 443):
        return None
    path = unquote(parts.path)
    return path.removeprefix(LIBRARY_BASE_PATH) if path.startswith(LIBRARY_BASE_PATH) else None


@dataclass(frozen=True)
class LibraryRules:
    rules: Mapping[str, LibraryRule]
    by_path: Mapping[str, tuple[LibraryRule, LibraryFileRule]] = field(init=False)

    def __post_init__(self) -> None:
        index: dict[str, tuple[LibraryRule, LibraryFileRule]] = {}
        for rule in self.rules.values():
            for item in rule.files:
                index[f"{rule.directory}/{item.path}"] = (rule, item)
        object.__setattr__(self, "by_path", index)

    def names(self) -> frozenset[str]:
        return frozenset(self.rules)

    def get(self, name: str) -> LibraryRule | None:
        return self.rules.get(name)

    def known(self, names: Iterable[str]) -> list[LibraryRule]:
        return [self.rules[name] for name in dict.fromkeys(names) if name in self.rules]

    def ordered(self, names: Iterable[str]) -> list[LibraryRule]:
        return sorted(self.known(names), key=lambda rule: (rule.load_order, rule.name))

    def files(self, names: Iterable[str], kind: str) -> list[LibraryFileRule]:
        return [item for rule in self.ordered(names) for item in rule.files if item.kind == kind]

    def scripts(self, names: Iterable[str]) -> list[LibraryFileRule]:
        return self.files(names, SCRIPT_KIND)

    def styles(self, names: Iterable[str]) -> list[LibraryFileRule]:
        return self.files(names, STYLE_KIND)

    def weight(self, names: Iterable[str]) -> int:
        return sum(rule.weight for rule in self.known(names))

    def size(self, names: Iterable[str]) -> int:
        return sum(rule.size for rule in self.known(names))

    def needs_webgl(self, names: Iterable[str]) -> bool:
        return any(rule.webgl for rule in self.known(names))

    def draws_on_canvas(self, names: Iterable[str]) -> bool:
        return any(rule.draws_on_canvas for rule in self.known(names))

    def global_owners(self) -> dict[str, str]:
        owners: dict[str, str] = {}
        for rule in sorted(self.rules.values(), key=lambda item: item.name):
            for name in sorted(rule.globals | rule.exposed_globals):
                owners.setdefault(name, rule.name)
        return owners

    def file_for_url(self, url: str) -> tuple[LibraryRule, LibraryFileRule] | None:
        path = library_path_of(url)
        return None if path is None else self.by_path.get(path)


EMPTY_RULES = LibraryRules(rules={})


def document_libraries(html: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(LIBRARY_URL_PATTERN.findall(html)))


def document_needs_webgl(html: str, rules: LibraryRules) -> bool:
    return rules.needs_webgl(document_libraries(html))


def rules_from_registry(registry: LibraryRegistry) -> LibraryRules:
    rules: dict[str, LibraryRule] = {}
    for name in registry.names():
        manifest = registry.get(name)
        files = tuple(
            LibraryFileRule(
                path=item.path,
                url=manifest.url(item),
                sha384=item.sha384,
                kind=item.kind,
                size=item.size,
            )
            for item in manifest.files
        )
        rules[manifest.name] = LibraryRule(
            name=manifest.name,
            version=manifest.version,
            weight=manifest.render_cost_weight,
            load_order=manifest.load_order,
            adapter=manifest.adapter,
            globals=frozenset(manifest.global_names),
            exposed_globals=frozenset(manifest.exposed_globals),
            banned_apis=frozenset(manifest.banned_apis),
            capabilities=frozenset(manifest.capabilities),
            files=files,
        )
    return LibraryRules(rules=rules)


@lru_cache(maxsize=1)
def load_library_rules() -> LibraryRules:
    return rules_from_registry(load_library_registry())
