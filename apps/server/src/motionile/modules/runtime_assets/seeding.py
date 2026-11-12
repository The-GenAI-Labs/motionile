import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final
from uuid import UUID

from pydantic import Field, ValidationError

from motionile.core.ids import new_id
from motionile.core.storage.base import Storage
from motionile.modules.media import runtime_asset_key, runtime_asset_preview_key
from motionile.modules.runtime_assets.domain import (
    EXTENSIONS,
    PREVIEW_CONTENT_TYPE,
    PREVIEW_EXTENSION,
    RuntimeAssetLimits,
)
from motionile.modules.runtime_assets.exceptions import RuntimeAssetRejectedError, RuntimeAssetTooLargeError
from motionile.modules.runtime_assets.models import RuntimeAsset
from motionile.modules.runtime_assets.repository import (
    NewRuntimeAsset,
    RuntimeAssetStoreFactory,
    SqlRuntimeAssetRepository,
    Transaction,
)
from motionile.modules.runtime_assets.schemas import RuntimeAssetFields
from motionile.modules.runtime_assets.service import build_preview, single_chunk
from motionile.modules.runtime_assets.validation import validate_asset

RECORD_NAME: Final = "licence.json"
PREVIEW_NAME: Final = "preview.png"
ASSET_STEM: Final = "asset"
SHA256_PATTERN: Final = r"^[0-9a-f]{64}$"
SEEDED_FIELDS: Final = (
    "title",
    "description",
    "tags",
    "licence",
    "licence_url",
    "source_url",
    "author",
    "attribution_required",
)


class SeedRecord(RuntimeAssetFields):
    file: str = Field(pattern=r"^asset\.(json|glb|png|jpg|webp)$")
    sha256: str = Field(pattern=SHA256_PATTERN)
    retrieved_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    origin: str = Field(min_length=1, max_length=120)
    notes: str = Field(min_length=1, max_length=1000)
    sources: list[dict[str, str]] = Field(default_factory=list[dict[str, str]], max_length=32)


@dataclass(frozen=True, slots=True)
class RuntimeAssetSeed:
    fields: RuntimeAssetFields
    content: bytes = field(repr=False)
    preview: bytes = field(repr=False)
    content_type: str
    facts: dict[str, Any]
    provenance: dict[str, Any]


@dataclass(frozen=True, slots=True)
class SeedReport:
    created: int = 0
    updated: int = 0
    unchanged: int = 0


class RuntimeAssetSeedError(Exception):
    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = list(problems)


def load_seed(folder: Path, limits: RuntimeAssetLimits) -> RuntimeAssetSeed:
    raw: Any = json.loads((folder / RECORD_NAME).read_text(encoding="utf-8"))
    record = SeedRecord.model_validate(raw)
    if record.slug != folder.name:
        raise ValueError(f"the slug {record.slug} does not match the folder name")
    content = (folder / record.file).read_bytes()
    if hashlib.sha256(content).hexdigest() != record.sha256:
        raise ValueError("the asset bytes do not match the recorded sha256")
    validated = validate_asset(record.kind, content, limits)
    if EXTENSIONS[validated.content_type] != record.file.removeprefix(f"{ASSET_STEM}."):
        raise ValueError("the file extension does not match the asset type")
    fields = RuntimeAssetFields.model_validate(record.model_dump(include=set(RuntimeAssetFields.model_fields)))
    provenance = {
        "origin": record.origin,
        "retrievedOn": record.retrieved_on,
        "notes": record.notes,
        "sources": record.sources,
    }
    return RuntimeAssetSeed(
        fields=fields,
        content=content,
        preview=(folder / PREVIEW_NAME).read_bytes(),
        content_type=validated.content_type,
        facts=dict(validated.facts),
        provenance=provenance,
    )


def load_seed_directory(directory: Path, limits: RuntimeAssetLimits | None = None) -> list[RuntimeAssetSeed]:
    bounds = limits or RuntimeAssetLimits()
    seeds: list[RuntimeAssetSeed] = []
    problems: list[str] = []
    for folder in sorted(path for path in directory.iterdir() if path.is_dir()):
        try:
            seeds.append(load_seed(folder, bounds))
        except (OSError, ValueError, ValidationError, RuntimeAssetRejectedError, RuntimeAssetTooLargeError) as error:
            problems.append(f"{folder.name}: {error}")
    if problems:
        raise RuntimeAssetSeedError(problems)
    return seeds


def seed_metadata(seed: RuntimeAssetSeed) -> dict[str, Any]:
    return {**seed.facts, "seed": seed.provenance}


class RuntimeAssetSeeder:
    def __init__(
        self,
        transaction: Transaction,
        storage: Storage,
        *,
        limits: RuntimeAssetLimits | None = None,
        store: RuntimeAssetStoreFactory = SqlRuntimeAssetRepository,
    ) -> None:
        self._transaction = transaction
        self._storage = storage
        self._limits = limits or RuntimeAssetLimits()
        self._store = store

    async def sync(self, seeds: Sequence[RuntimeAssetSeed]) -> SeedReport:
        created = updated = unchanged = 0
        for seed in seeds:
            async with self._transaction() as session:
                existing = await self._store(session).get_by_slug(seed.fields.slug)
            if existing is None:
                await self._create(seed)
                created += 1
            elif await self._refresh(existing, seed):
                updated += 1
            else:
                unchanged += 1
        return SeedReport(created, updated, unchanged)

    async def _put(self, asset_id: UUID, seed: RuntimeAssetSeed) -> tuple[str, str]:
        storage_key = runtime_asset_key(asset_id, EXTENSIONS[seed.content_type])
        preview_key = runtime_asset_preview_key(asset_id, PREVIEW_EXTENSION)
        preview = await build_preview(seed.preview, self._limits.preview_max_side)
        await self._storage.put(storage_key, single_chunk(seed.content), content_type=seed.content_type)
        await self._storage.put(preview_key, single_chunk(preview), content_type=PREVIEW_CONTENT_TYPE)
        return storage_key, preview_key

    async def _create(self, seed: RuntimeAssetSeed) -> None:
        asset_id = new_id()
        storage_key, preview_key = await self._put(asset_id, seed)
        fields = seed.fields
        async with self._transaction() as session:
            await self._store(session).insert(
                NewRuntimeAsset(
                    id=asset_id,
                    kind=fields.kind,
                    slug=fields.slug,
                    title=fields.title,
                    description=fields.description,
                    tags=list(fields.tags),
                    storage_key=storage_key,
                    content_type=seed.content_type,
                    size_bytes=len(seed.content),
                    sha256=hashlib.sha256(seed.content).digest(),
                    licence=fields.licence,
                    licence_url=fields.licence_url,
                    source_url=fields.source_url,
                    author=fields.author,
                    attribution_required=fields.attribution_required,
                    enabled=not fields.attribution_required,
                    preview_key=preview_key,
                    metadata=seed_metadata(seed),
                )
            )

    async def _refresh(self, existing: RuntimeAsset, seed: RuntimeAssetSeed) -> bool:
        digest = hashlib.sha256(seed.content).digest()
        values: dict[str, Any] = {
            name: getattr(seed.fields, name)
            for name in SEEDED_FIELDS
            if getattr(seed.fields, name) != getattr(existing, name)
        }
        if seed.fields.kind != existing.kind:
            raise RuntimeAssetSeedError([f"{seed.fields.slug}: a seed cannot change the kind of an existing asset"])
        metadata = seed_metadata(seed)
        if metadata != existing.metadata_:
            values["metadata"] = metadata
        if digest != bytes(existing.sha256) or existing.preview_key is None:
            storage_key, preview_key = await self._put(existing.id, seed)
            values |= {
                "storage_key": storage_key,
                "preview_key": preview_key,
                "content_type": seed.content_type,
                "size_bytes": len(seed.content),
                "sha256": digest,
            }
        if seed.fields.attribution_required and existing.enabled:
            values["enabled"] = False
        if not values:
            return False
        if "metadata" in values:
            values["metadata_"] = values.pop("metadata")
        async with self._transaction() as session:
            await self._store(session).update(existing.id, values)
        return True
