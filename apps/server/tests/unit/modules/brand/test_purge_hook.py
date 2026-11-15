from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.media import fake_session
from tests.fakes.resources import make_resources
from tests.fakes.settings import make_settings
from tests.fakes.storage import InMemoryStorage

from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.core.resources import Resources
from motionile.modules.brand import hooks
from motionile.modules.brand.models import BrandProfile
from motionile.modules.brand.preview_state import PendingPreview, PreviewState, RedisPreviewStates
from motionile.modules.users import purge_registry

USER = UUID("0199eb00-0000-7000-8000-0000000000b1")
OTHER = UUID("0199eb00-0000-7000-8000-0000000000b2")
PROFILE = UUID("0199eb00-0000-7000-8000-0000000000c1")
FOREIGN_PROFILE = UUID("0199eb00-0000-7000-8000-0000000000c2")
PREVIEW = UUID("0199eb00-0000-7000-8000-0000000000d1")
TTL = timedelta(hours=1)


OWNED: Final[Mapping[UUID, tuple[UUID, ...]]] = {USER: (PROFILE,), OTHER: (FOREIGN_PROFILE,)}


class ProfilesOf:
    def __init__(self, session: AsyncSession) -> None:
        del session

    async def all_of(self, user_id: UUID) -> list[BrandProfile]:
        return [BrandProfile(id=profile_id, pronunciation_sync={}) for profile_id in OWNED.get(user_id, ())]


class NoAssets:
    def __init__(self) -> None:
        self.prefixes: list[str] = []

    async def delete_by_prefix(self, session: AsyncSession, user_id: UUID, prefix: str) -> int:
        del session, user_id
        self.prefixes.append(prefix)
        return 0


async def one_chunk() -> AsyncIterator[bytes]:
    yield b"\x89PNG"


def ready_state() -> PreviewState:
    return PreviewState(
        preview_id=PREVIEW, status="ready", scene_ids=("brand-outro",), requested_at=datetime(2026, 11, 15, tzinfo=UTC)
    )


async def test_the_purge_hook_removes_the_users_preview_stills_and_states(monkeypatch: pytest.MonkeyPatch) -> None:
    resources = make_resources(make_settings())
    storage = InMemoryStorage()
    resources.storage = storage
    resources.redis_store = RedisStore(FakeRedis(), RedisKeyBuilder("test"))
    assets = NoAssets()
    monkeypatch.setattr(hooks, "SqlBrandProfileRepository", ProfilesOf)

    def assets_of(_resources: Resources) -> NoAssets:
        return assets

    monkeypatch.setattr(hooks, "assets_for", assets_of)
    remove = [
        f"work/brand-previews/u/{USER}/{PROFILE}/{PREVIEW}/brand-outro-16x9.png",
        f"work/brand-previews/u/{USER}/{PROFILE}/{PREVIEW}/brand-intro-9x16.png",
    ]
    keep = [
        f"work/brand-previews/u/{OTHER}/{FOREIGN_PROFILE}/{PREVIEW}/brand-outro-16x9.png",
        f"work/renders/{PREVIEW}/audio.wav",
    ]
    for key in [*remove, *keep]:
        await storage.put(key, one_chunk(), content_type="image/png")
    states = RedisPreviewStates(resources.redis_store)
    for user_id, profile_id in ((USER, PROFILE), (OTHER, FOREIGN_PROFILE)):
        await states.save(user_id, profile_id, ready_state(), TTL)
        await states.claim(user_id, PendingPreview(profile_id=profile_id, preview_id=PREVIEW), TTL)

    await hooks.purge_user_brand_profiles(resources, fake_session(), USER)

    assert sorted(storage.objects) == sorted(keep)
    assert await states.load(USER, PROFILE) is None
    assert await states.load(OTHER, FOREIGN_PROFILE) is not None
    assert await states.claim(USER, PendingPreview(profile_id=PROFILE, preview_id=UUID(int=9)), TTL)
    assert not await states.claim(OTHER, PendingPreview(profile_id=FOREIGN_PROFILE, preview_id=UUID(int=9)), TTL)
    assert assets.prefixes == [f"brand/u/{USER}/"]
    assert "brand_profiles" in purge_registry.names()
    await resources.aclose()
