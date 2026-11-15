from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis

from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.modules.brand.preview_state import PendingPreview, PreviewState, RedisPreviewStates

USER = UUID(int=1)
OTHER = UUID(int=2)
PROFILE = UUID(int=10)
SECOND_PROFILE = UUID(int=11)
PREVIEW = UUID(int=20)
NEWER_PREVIEW = UUID(int=21)
TTL = timedelta(hours=2)


@pytest.fixture
def store() -> RedisStore:
    return RedisStore(FakeRedis(), RedisKeyBuilder("test"))


def pending(profile_id: UUID = PROFILE, preview_id: UUID = PREVIEW) -> PendingPreview:
    return PendingPreview(profile_id=profile_id, preview_id=preview_id)


def state() -> PreviewState:
    requested_at = datetime(2026, 11, 15, tzinfo=UTC)
    return PreviewState(preview_id=PREVIEW, status="pending", scene_ids=("brand-outro",), requested_at=requested_at)


async def test_one_claim_per_user_and_a_repeat_of_the_same_claim_holds(store: RedisStore) -> None:
    states = RedisPreviewStates(store)
    assert await states.claim(USER, pending(), TTL)
    assert await states.claim(USER, pending(), TTL)
    assert not await states.claim(USER, pending(SECOND_PROFILE, NEWER_PREVIEW), TTL)
    assert not await states.claim(USER, pending(PROFILE, NEWER_PREVIEW), TTL)
    assert await states.claim(OTHER, pending(SECOND_PROFILE, NEWER_PREVIEW), TTL)
    ttl_ms = await store.client.pttl(store.keys.key("brand.preview_pending", str(USER)))
    assert 0 < ttl_ms <= TTL.total_seconds() * 1000


async def test_release_frees_only_the_matching_preview(store: RedisStore) -> None:
    states = RedisPreviewStates(store)
    await states.claim(USER, pending(), TTL)
    await states.release(USER, NEWER_PREVIEW)
    assert not await states.claim(USER, pending(SECOND_PROFILE, NEWER_PREVIEW), TTL)
    await states.release(USER, PREVIEW)
    assert await states.claim(USER, pending(SECOND_PROFILE, NEWER_PREVIEW), TTL)


async def test_delete_removes_the_state_and_the_claim_of_that_profile_only(store: RedisStore) -> None:
    states = RedisPreviewStates(store)
    await states.save(USER, PROFILE, state(), TTL)
    await states.claim(USER, pending(), TTL)
    await states.delete(USER, SECOND_PROFILE)
    assert not await states.claim(USER, pending(SECOND_PROFILE, NEWER_PREVIEW), TTL)
    await states.delete(USER, PROFILE)
    assert await states.load(USER, PROFILE) is None
    assert await states.claim(USER, pending(SECOND_PROFILE, NEWER_PREVIEW), TTL)


async def test_an_unreadable_claim_is_replaced_and_forget_pending_clears_it(store: RedisStore) -> None:
    states = RedisPreviewStates(store)
    key = store.keys.key("brand.preview_pending", str(USER))
    await store.set(key, b"not json", ttl=TTL)
    assert await states.claim(USER, pending(), TTL)
    await states.forget_pending(USER)
    assert await store.get(key) is None


async def test_delete_if_equal_leaves_a_changed_value_in_place(store: RedisStore) -> None:
    key = store.keys.key("brand.preview_pending", str(USER))
    await store.set(key, b"current", ttl=TTL)
    assert not await store.delete_if_equal(key, b"stale")
    assert await store.get(key) == b"current"
    assert await store.delete_if_equal(key, b"current")
    assert await store.get(key) is None
    assert not await store.delete_if_equal(key, b"current")
