import hashlib
from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from tests.fakes.runtime_assets import BASE_TIME, RuntimeAssetWorld
from tests.fakes.storage import InMemoryStorage
from tests.unit.modules.runtime_assets.support import lottie_bytes, png_bytes, triangle_glb

from motionile.core.ids import new_id
from motionile.modules.runtime_assets import (
    RuntimeAssetCatalog,
    RuntimeAssetCatalogEntry,
    RuntimeAssetIntegrityError,
    RuntimeAssetPayloads,
    RuntimeAssetPayloadTooLargeError,
)
from motionile.modules.runtime_assets.models import RuntimeAsset

CONTENT_TYPES = {"lottie": "application/json", "gltf": "model/gltf-binary", "texture": "image/png"}


async def single(data: bytes) -> AsyncIterator[bytes]:
    yield data


@dataclass(frozen=True, slots=True)
class Spec:
    slug: str
    kind: str
    body: bytes
    enabled: bool = True


async def add(world: RuntimeAssetWorld, storage: InMemoryStorage, spec: Spec) -> RuntimeAsset:
    slug, kind, body, enabled = spec.slug, spec.kind, spec.body, spec.enabled
    asset_id = new_id()
    key = f"runtime-assets/{asset_id}/asset.bin"
    await storage.put(key, single(body), content_type=CONTENT_TYPES[kind])
    row = RuntimeAsset(
        id=asset_id,
        kind=kind,
        slug=slug,
        title=slug,
        description=f"{slug} description",
        tags=["tag", kind],
        storage_key=key,
        content_type=CONTENT_TYPES[kind],
        size_bytes=len(body),
        sha256=hashlib.sha256(body).digest(),
        licence="CC0-1.0",
        licence_url="https://creativecommons.org/publicdomain/zero/1.0/",
        source_url="https://motionile.example/",
        author="Motionile",
        attribution_required=False,
        enabled=enabled,
        preview_key=None,
        metadata_={},
        created_by=None,
        created_at=BASE_TIME,
        updated_at=BASE_TIME,
    )
    world.rows[asset_id] = row
    return row


@pytest.fixture
def world() -> RuntimeAssetWorld:
    return RuntimeAssetWorld()


@pytest.fixture
def storage() -> InMemoryStorage:
    return InMemoryStorage()


async def test_the_catalog_lists_only_enabled_assets_by_kind_and_slug(
    world: RuntimeAssetWorld, storage: InMemoryStorage
) -> None:
    phone = await add(world, storage, Spec("device-phone", "gltf", triangle_glb()))
    await add(world, storage, Spec("icon-star", "lottie", lottie_bytes()))
    await add(world, storage, Spec("icon-check", "lottie", lottie_bytes()))
    await add(world, storage, Spec("icon-hidden", "lottie", lottie_bytes(), enabled=False))

    entries = await RuntimeAssetCatalog(world.transaction, world.store).enabled()

    assert [entry.slug for entry in entries] == ["device-phone", "icon-check", "icon-star"]
    assert entries[0] == RuntimeAssetCatalogEntry(
        id=phone.id,
        slug="device-phone",
        kind="gltf",
        tags=("tag", "gltf"),
        description="device-phone description",
        licence="CC0-1.0",
    )


async def test_payloads_load_enabled_assets_by_slug_with_verified_bytes(
    world: RuntimeAssetWorld, storage: InMemoryStorage
) -> None:
    lottie = lottie_bytes()
    texture = png_bytes()
    await add(world, storage, Spec("icon-check", "lottie", lottie))
    await add(world, storage, Spec("texture-grid", "texture", texture))
    await add(world, storage, Spec("icon-off", "lottie", lottie, enabled=False))
    payloads = RuntimeAssetPayloads(world.transaction, storage, max_total_bytes=1_000_000, store=world.store)

    loaded = await payloads.load(["icon-check", "texture-grid", "icon-off", "missing"])

    assert sorted(loaded) == ["icon-check", "texture-grid"]
    assert (loaded["icon-check"].kind, loaded["icon-check"].body) == ("lottie", lottie)
    assert loaded["texture-grid"].content_type == "image/png"
    assert await payloads.load([]) == {}


async def test_payloads_refuse_a_composition_over_the_byte_budget(
    world: RuntimeAssetWorld, storage: InMemoryStorage
) -> None:
    await add(world, storage, Spec("device-phone", "gltf", triangle_glb()))
    payloads = RuntimeAssetPayloads(world.transaction, storage, max_total_bytes=10, store=world.store)

    with pytest.raises(RuntimeAssetPayloadTooLargeError):
        await payloads.load(["device-phone"])


async def test_payloads_refuse_bytes_that_no_longer_match_the_record(
    world: RuntimeAssetWorld, storage: InMemoryStorage
) -> None:
    row = await add(world, storage, Spec("icon-check", "lottie", lottie_bytes()))
    await storage.put(row.storage_key, single(b"x" * row.size_bytes), content_type="application/json")
    payloads = RuntimeAssetPayloads(world.transaction, storage, max_total_bytes=1_000_000, store=world.store)

    with pytest.raises(RuntimeAssetIntegrityError):
        await payloads.load(["icon-check"])

    await storage.put(row.storage_key, single(b"x" * (row.size_bytes + 1)), content_type="application/json")
    with pytest.raises(RuntimeAssetIntegrityError):
        await payloads.load(["icon-check"])
