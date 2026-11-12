import re
from collections.abc import Collection, Mapping
from itertools import batched
from typing import Final, Literal, Protocol

from motionile.core.errors import AppError
from motionile.core.storage.base import Storage
from motionile.engine.render.runtime import RuntimeVersion
from motionile.modules.media.domain import RenderFailureCode
from motionile.modules.media.ports import Transaction

type RuntimeAssetKind = Literal["lottie", "gltf", "texture", "environment"]

QUOTED_SLUG: Final = re.compile(r"(?=([\"'`])([a-z0-9]+(?:-[a-z0-9]+)*)\1)")
MAX_SLUG_LENGTH: Final = 64
LOAD_BATCH_SIZE: Final = 500
STAGED_RUNTIMES: Final = frozenset({RuntimeVersion.V1_2})
STAGING_FAILURES: Final[Mapping[str, tuple[RenderFailureCode, str]]] = {
    RenderFailureCode.RUNTIME_ASSETS_TOO_LARGE.value: (
        RenderFailureCode.RUNTIME_ASSETS_TOO_LARGE,
        "The curated runtime assets the composition uses exceed the per-render budget.",
    ),
    RenderFailureCode.RUNTIME_ASSET_INTEGRITY.value: (
        RenderFailureCode.RUNTIME_ASSET_INTEGRITY,
        "A curated runtime asset does not match its recorded size or checksum.",
    ),
}


class RuntimeAssetData(Protocol):
    @property
    def kind(self) -> RuntimeAssetKind: ...

    @property
    def content_type(self) -> str: ...

    @property
    def body(self) -> bytes: ...


class RuntimeAssetSource(Protocol):
    async def load(self, slugs: Collection[str]) -> Mapping[str, RuntimeAssetData]: ...


class RuntimeAssetSourceFactory(Protocol):
    def __call__(self, transaction: Transaction, storage: Storage, *, max_total_bytes: int) -> RuntimeAssetSource: ...


class NoRuntimeAssets:
    async def load(self, slugs: Collection[str]) -> Mapping[str, RuntimeAssetData]:
        del slugs
        return {}


class RuntimeAssetSources:
    def __init__(self) -> None:
        self._factory: RuntimeAssetSourceFactory | None = None

    @property
    def registered(self) -> bool:
        return self._factory is not None

    def register(self, factory: RuntimeAssetSourceFactory) -> None:
        if self._factory is not None and self._factory is not factory:
            raise ValueError("a runtime asset source is already registered")
        self._factory = factory

    def source(self, transaction: Transaction, storage: Storage, *, max_total_bytes: int) -> RuntimeAssetSource:
        factory = self._factory
        if factory is None:
            return NoRuntimeAssets()
        return factory(transaction, storage, max_total_bytes=max_total_bytes)


runtime_asset_sources = RuntimeAssetSources()


class RuntimeAssetStagingError(Exception):
    def __init__(self, code: RenderFailureCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def staging_error(code: RenderFailureCode) -> RuntimeAssetStagingError:
    return RuntimeAssetStagingError(*STAGING_FAILURES[code.value])


def quoted_slugs(html: str) -> tuple[str, ...]:
    found = {match.group(2) for match in QUOTED_SLUG.finditer(html) if len(match.group(2)) <= MAX_SLUG_LENGTH}
    return tuple(sorted(found))


async def load_batch(source: RuntimeAssetSource, slugs: tuple[str, ...]) -> Mapping[str, RuntimeAssetData]:
    try:
        loaded = await source.load(slugs)
    except AppError as error:
        failure = STAGING_FAILURES.get(error.code)
        if failure is None:
            raise
        raise RuntimeAssetStagingError(*failure) from error
    requested = frozenset(slugs)
    return {slug: item for slug, item in loaded.items() if slug in requested}


async def stage_runtime_assets(
    source: RuntimeAssetSource,
    html: str,
    runtime: RuntimeVersion,
    *,
    max_total_bytes: int,
) -> dict[str, RuntimeAssetData]:
    if runtime not in STAGED_RUNTIMES:
        return {}
    staged: dict[str, RuntimeAssetData] = {}
    for slugs in batched(quoted_slugs(html), LOAD_BATCH_SIZE, strict=False):
        staged.update(await load_batch(source, slugs))
        if sum(len(item.body) for item in staged.values()) > max_total_bytes:
            raise staging_error(RenderFailureCode.RUNTIME_ASSETS_TOO_LARGE)
    return staged
