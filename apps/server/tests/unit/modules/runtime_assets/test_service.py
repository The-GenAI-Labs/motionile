import hashlib
from dataclasses import dataclass, field, replace
from datetime import timedelta
from ipaddress import ip_address
from typing import Any
from uuid import UUID

import pytest
from tests.fakes.runtime_assets import RuntimeAssetWorld, ScriptedScreen
from tests.fakes.storage import InMemoryStorage
from tests.unit.modules.runtime_assets.support import (
    ACTOR,
    data_uri,
    jpeg_bytes,
    lottie_bytes,
    png_bytes,
    textured_glb,
    triangle_glb,
)

from motionile.core.errors import AppError
from motionile.core.ids import new_id
from motionile.modules.audit import AuditContext, AuditEvent
from motionile.modules.runtime_assets import service as service_module
from motionile.modules.runtime_assets.domain import RuntimeAssetLimits
from motionile.modules.runtime_assets.exceptions import (
    RuntimeAssetAttributionUnsupportedError,
    RuntimeAssetNotFoundError,
    RuntimeAssetRejectedError,
    RuntimeAssetSlugTakenError,
    RuntimeAssetTooLargeError,
    RuntimeAssetUpdateEmptyError,
)
from motionile.modules.runtime_assets.repository import RuntimeAssetFilter
from motionile.modules.runtime_assets.schemas import RuntimeAssetFields
from motionile.modules.runtime_assets.service import RuntimeAssetDeps, RuntimeAssetService, RuntimeAssetUpload

URL_TTL = timedelta(seconds=600)


@dataclass
class Harness:
    world: RuntimeAssetWorld
    storage: InMemoryStorage
    screen: ScriptedScreen
    service: RuntimeAssetService
    audit: list[tuple[AuditEvent, AuditContext | None]] = field(
        default_factory=list[tuple[AuditEvent, AuditContext | None]]
    )


def build(monkeypatch: pytest.MonkeyPatch, limits: RuntimeAssetLimits | None = None) -> Harness:
    world = RuntimeAssetWorld()
    storage = InMemoryStorage()
    screen = ScriptedScreen()
    service = RuntimeAssetService(
        RuntimeAssetDeps(
            transaction=world.transaction,
            store=world.store,
            storage=storage,
            screen=screen,
            url_ttl=URL_TTL,
            limits=limits or RuntimeAssetLimits(),
        )
    )
    recorded: list[tuple[AuditEvent, AuditContext | None]] = []

    async def record(session: object, event: AuditEvent, context: AuditContext | None = None) -> UUID:
        del session
        recorded.append((event, context))
        return new_id()

    monkeypatch.setattr(service_module, "record_audit", record)
    return Harness(world, storage, screen, service, recorded)


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Harness:
    return build(monkeypatch)


def fields(**overrides: Any) -> RuntimeAssetFields:
    values: dict[str, Any] = {
        "kind": "lottie",
        "slug": "icon-check",
        "title": "Check mark",
        "description": "A check mark that draws itself.",
        "tags": ["icon", "success"],
        "licence": "CC0-1.0",
        "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "source_url": "https://motionile.example/assets/icon-check",
        "author": "Motionile",
    }
    values.update(overrides)
    return RuntimeAssetFields.model_validate(values)


def upload(content: bytes | None = None, preview: bytes | None = None, **overrides: Any) -> RuntimeAssetUpload:
    return RuntimeAssetUpload(fields=fields(**overrides), content=content or lottie_bytes(), preview=preview)


async def test_a_lottie_upload_is_scanned_validated_stored_and_starts_disabled(harness: Harness) -> None:
    content = lottie_bytes()

    view = await harness.service.upload(ACTOR, upload(content), AuditContext(ip=ip_address("203.0.113.9")))

    row = harness.world.rows[view.id]
    assert harness.screen.files == [content]
    assert row.storage_key == f"runtime-assets/{view.id}/asset.json"
    assert harness.storage.objects[row.storage_key].data == content
    assert harness.storage.objects[row.storage_key].content_type == "application/json"
    assert bytes(row.sha256) == hashlib.sha256(content).digest()
    assert view.sha256 == hashlib.sha256(content).hexdigest()
    assert view.enabled is False
    assert view.preview_url is None
    assert view.download_url.endswith("filename=icon-check.json")
    assert view.metadata["durationMs"] == 2000
    assert view.created_by == ACTOR
    event, context = harness.audit[0]
    assert event.action == "runtime_asset.created"
    assert event.target_type == "runtime_asset"
    assert event.metadata == {"slug": "icon-check", "kind": "lottie", "licence": "CC0-1.0"}
    assert context is not None


async def test_texture_uploads_are_screened_as_images_and_get_a_preview(harness: Harness) -> None:
    image = png_bytes(64, 32)

    view = await harness.service.upload(ACTOR, upload(image, kind="texture", slug="texture-grid"))

    row = harness.world.rows[view.id]
    assert harness.screen.images == [(image, "image/png")]
    assert harness.screen.files == []
    assert row.content_type == "image/png"
    preview_key = f"runtime-assets/{view.id}/preview.webp"
    assert row.preview_key == preview_key
    assert harness.storage.objects[preview_key].data[8:12] == b"WEBP"
    assert view.preview_url is not None
    assert view.metadata == {"width": 64, "height": 32}


async def test_an_image_kind_that_is_not_an_image_is_scanned_as_a_file_then_rejected(harness: Harness) -> None:
    with pytest.raises(RuntimeAssetRejectedError) as caught:
        await harness.service.upload(ACTOR, upload(b"MZ not an image", kind="texture", slug="texture-x"))

    assert caught.value.code == "image_invalid"
    assert harness.screen.files == [b"MZ not an image"]
    assert harness.storage.objects == {}


async def test_glb_textures_and_an_uploaded_preview_are_screened_as_images(harness: Harness) -> None:
    texture = png_bytes(4, 4, (200, 10, 10))
    preview = jpeg_bytes(32, 32)
    content = textured_glb(texture)

    view = await harness.service.upload(ACTOR, upload(content, preview, kind="gltf", slug="device-phone"))

    assert harness.screen.files == [content]
    assert harness.screen.images == [(texture, "image/png"), (preview, "image/jpeg")]
    assert harness.world.rows[view.id].content_type == "model/gltf-binary"
    assert view.preview_url is not None


async def test_embedded_lottie_images_are_screened(harness: Harness) -> None:
    image = png_bytes()
    asset = {"id": "image_0", "w": 8, "h": 8, "u": "", "p": data_uri("image/png", image), "e": 1}

    await harness.service.upload(ACTOR, upload(lottie_bytes(assets=[asset])))

    assert harness.screen.images == [(image, "image/png")]


async def test_a_screening_refusal_stops_before_validation_or_storage(harness: Harness) -> None:
    harness.screen.refuse = b"glTF"

    with pytest.raises(AppError) as caught:
        await harness.service.upload(ACTOR, upload(triangle_glb(), kind="gltf", slug="device-laptop"))

    assert caught.value.code == "malware_detected"
    assert harness.storage.objects == {}
    assert harness.world.rows == {}


async def test_a_rejected_asset_is_never_stored(harness: Harness) -> None:
    with pytest.raises(RuntimeAssetRejectedError):
        await harness.service.upload(
            ACTOR, upload(triangle_glb(extensionsUsed=["KHR_draco_mesh_compression"]), kind="gltf")
        )

    assert harness.storage.objects == {}


async def test_an_invalid_preview_is_rejected(harness: Harness) -> None:
    with pytest.raises(RuntimeAssetRejectedError) as caught:
        await harness.service.upload(ACTOR, upload(preview=b"<svg/>"))

    assert caught.value.code == "preview_invalid"


async def test_size_limits_apply_to_the_file_and_the_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    small = build(monkeypatch, replace(RuntimeAssetLimits(), max_asset_bytes=10, max_preview_bytes=10))

    with pytest.raises(RuntimeAssetTooLargeError):
        await small.service.upload(ACTOR, upload())
    with pytest.raises(RuntimeAssetTooLargeError):
        await small.service.upload(ACTOR, upload(b"{}", png_bytes()))


async def test_a_taken_slug_is_refused_before_any_work(harness: Harness) -> None:
    await harness.service.upload(ACTOR, upload())
    harness.screen.files.clear()

    with pytest.raises(RuntimeAssetSlugTakenError):
        await harness.service.upload(ACTOR, upload())

    assert harness.screen.files == []


async def test_a_slug_race_discards_the_stored_objects(harness: Harness) -> None:
    harness.world.race_on_insert = True

    with pytest.raises(RuntimeAssetSlugTakenError):
        await harness.service.upload(ACTOR, upload(png_bytes(16, 8), kind="environment", slug="env-studio"))

    assert harness.storage.objects == {}


async def test_updates_change_only_editable_fields_and_are_audited(harness: Harness) -> None:
    view = await harness.service.upload(ACTOR, upload())

    updated = await harness.service.update(ACTOR, view.id, {"title": "Tick", "tags": ["icon"], "slug": "other"})

    assert updated.title == "Tick"
    assert updated.tags == ["icon"]
    assert updated.slug == "icon-check"
    assert harness.audit[-1][0].metadata == {"fields": ["tags", "title"]}
    with pytest.raises(RuntimeAssetUpdateEmptyError):
        await harness.service.update(ACTOR, view.id, {"slug": "other"})
    with pytest.raises(RuntimeAssetNotFoundError):
        await harness.service.update(ACTOR, new_id(), {"title": "x"})


async def test_enabling_and_disabling_is_idempotent_and_audited(harness: Harness) -> None:
    view = await harness.service.upload(ACTOR, upload())

    enabled = await harness.service.set_enabled(ACTOR, view.id, enabled=True)
    again = await harness.service.set_enabled(ACTOR, view.id, enabled=True)
    disabled = await harness.service.set_enabled(ACTOR, view.id, enabled=False)

    assert (enabled.enabled, again.enabled, disabled.enabled) == (True, True, False)
    assert [event.action for event, _ in harness.audit] == [
        "runtime_asset.created",
        "runtime_asset.enabled",
        "runtime_asset.disabled",
    ]


async def test_assets_that_require_attribution_can_never_be_enabled(harness: Harness) -> None:
    attributed = await harness.service.upload(ACTOR, upload(attribution_required=True))
    plain = await harness.service.upload(ACTOR, upload(slug="icon-star"))
    await harness.service.set_enabled(ACTOR, plain.id, enabled=True)

    with pytest.raises(RuntimeAssetAttributionUnsupportedError):
        await harness.service.set_enabled(ACTOR, attributed.id, enabled=True)
    with pytest.raises(RuntimeAssetAttributionUnsupportedError):
        await harness.service.update(ACTOR, plain.id, {"attribution_required": True})


async def test_listing_pages_newest_first_and_filters(harness: Harness) -> None:
    first = await harness.service.upload(ACTOR, upload(slug="icon-a"))
    second = await harness.service.upload(ACTOR, upload(slug="icon-b"))
    third = await harness.service.upload(ACTOR, upload(png_bytes(), kind="texture", slug="texture-a"))
    await harness.service.set_enabled(ACTOR, first.id, enabled=True)

    page = await harness.service.list_assets(RuntimeAssetFilter(), None, 2)
    rest = await harness.service.list_assets(RuntimeAssetFilter(), page.next_cursor, 2)
    lotties = await harness.service.list_assets(RuntimeAssetFilter(kind="lottie"), None, 10)
    enabled = await harness.service.list_assets(RuntimeAssetFilter(enabled=True), None, 10)

    assert [item.id for item in page.items] == [third.id, second.id]
    assert [item.id for item in rest.items] == [first.id]
    assert rest.next_cursor is None
    assert {item.slug for item in lotties.items} == {"icon-a", "icon-b"}
    assert [item.slug for item in enabled.items] == ["icon-a"]


async def test_getting_an_unknown_asset_is_not_found(harness: Harness) -> None:
    with pytest.raises(RuntimeAssetNotFoundError):
        await harness.service.get(new_id())
