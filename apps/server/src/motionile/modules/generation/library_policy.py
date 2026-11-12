from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import RenderSettings
from motionile.engine.ai.ports import RuntimeAssetCatalog, RuntimeAssetEntry
from motionile.engine.ai.scenes.models import DEFAULT_MAX_LIBRARIES_PER_SCENE, DEFAULT_MAX_LIBRARY_BYTES, SceneBudgets
from motionile.modules.generation.ports import SettingsReader
from motionile.modules.runtime_assets import RuntimeAssetCatalogEntry

RUNTIME_ONE_TWO_KEY: Final = "render.runtime_1_2_enabled"
MAX_LIBRARIES_KEY: Final = "render.max_libraries_per_scene"
MAX_JOB_WEIGHT_KEY: Final = "render.max_job_weight"


@dataclass(frozen=True, slots=True)
class RenderCaps:
    max_libraries_per_scene: int = DEFAULT_MAX_LIBRARIES_PER_SCENE
    max_library_bytes: int = DEFAULT_MAX_LIBRARY_BYTES

    @classmethod
    def from_settings(cls, render: RenderSettings) -> "RenderCaps":
        return cls(max_libraries_per_scene=render.max_libraries_per_scene, max_library_bytes=render.max_library_bytes)


@dataclass(frozen=True, slots=True)
class LibraryPolicy:
    enabled: bool
    budgets: SceneBudgets


def integer_setting(key: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"setting {key} is not an integer")
    return value


async def library_policy(reader: SettingsReader, session: AsyncSession, caps: RenderCaps) -> LibraryPolicy:
    enabled = await reader.value(session, RUNTIME_ONE_TWO_KEY)
    if not isinstance(enabled, bool):
        raise TypeError(f"setting {RUNTIME_ONE_TWO_KEY} is not a boolean")
    per_scene = integer_setting(MAX_LIBRARIES_KEY, await reader.value(session, MAX_LIBRARIES_KEY))
    job_weight = integer_setting(MAX_JOB_WEIGHT_KEY, await reader.value(session, MAX_JOB_WEIGHT_KEY))
    budgets = SceneBudgets(
        max_libraries_per_scene=min(per_scene, caps.max_libraries_per_scene),
        max_job_weight=job_weight,
        max_library_bytes=caps.max_library_bytes,
    )
    return LibraryPolicy(enabled=enabled, budgets=budgets)


class CuratedAssetSource(Protocol):
    async def enabled(self) -> Sequence[RuntimeAssetCatalogEntry]: ...


class CuratedAssetCatalog:
    def __init__(self, inner: CuratedAssetSource) -> None:
        self._inner = inner

    async def enabled(self) -> Sequence[RuntimeAssetEntry]:
        return [
            RuntimeAssetEntry(
                slug=entry.slug,
                kind=entry.kind,
                tags=entry.tags,
                description=entry.description,
                licence=entry.licence,
            )
            for entry in await self._inner.enabled()
        ]


async def curated_slugs(catalog: RuntimeAssetCatalog | None) -> frozenset[str] | None:
    if catalog is None:
        return None
    return frozenset(entry.slug for entry in await catalog.enabled())
