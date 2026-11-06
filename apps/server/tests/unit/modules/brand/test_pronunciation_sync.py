from collections.abc import Sequence
from uuid import UUID

import pytest
from tests.unit.modules.brand.support import SYNC_MODEL, USER, Harness, build_harness

from motionile.engine.audio.providers.base import ProviderRejectedError, ProviderUnavailableError
from motionile.engine.audio.providers.fake import FakePronunciationDictionaries
from motionile.engine.brand.pronunciation import DictionaryRule, DictionaryVersion
from motionile.modules.brand.models import BrandProfile
from motionile.modules.brand.pronunciation_sync import (
    DictionaryTarget,
    PronunciationSyncer,
    PronunciationSyncState,
    SyncOutcome,
    entries_of,
    plan_for,
    sync_state_of,
)
from motionile.modules.brand.schemas import BrandProfileCreateRequest, BrandProfileUpdateRequest

ALIAS = {"term": "Motionile", "spokenAs": "Mo shun ile"}
IPA_ONLY = {"term": "Nguyen", "ipa": "ŋwiən"}


@pytest.fixture
def harness() -> Harness:
    return build_harness()


async def created(harness: Harness, *entries: dict[str, str]) -> UUID:
    request = BrandProfileCreateRequest.model_validate({"name": "Acme", "pronunciations": list(entries)})
    return (await harness.service.create_profile(USER, request)).id


def state_of(harness: Harness, profile_id: UUID) -> PronunciationSyncState:
    state = sync_state_of(harness.world.profiles[profile_id].pronunciation_sync)
    assert state is not None
    return state


async def test_a_first_sync_creates_a_dictionary_and_pins_its_version(harness: Harness) -> None:
    profile_id = await created(harness, ALIAS)
    assert await harness.syncer.sync(USER, profile_id) is SyncOutcome.SYNCED
    state = state_of(harness, profile_id)
    assert (state.status, state.model, state.rules_count) == ("synced", SYNC_MODEL, 1)
    assert harness.dictionaries.calls == [f"create:motionile-brand-{profile_id}"]
    profile = harness.world.profiles[profile_id]
    plan = plan_for(entries_of(profile.pronunciations), profile.pronunciation_sync)
    assert plan.dictionary is not None
    assert plan.dictionary.version_id == state.version_id


async def test_an_unchanged_profile_is_not_pushed_again(harness: Harness) -> None:
    profile_id = await created(harness, ALIAS)
    await harness.syncer.sync(USER, profile_id)
    assert await harness.syncer.sync(USER, profile_id) is SyncOutcome.UNCHANGED
    assert len(harness.dictionaries.calls) == 1


async def test_an_edit_replaces_the_rules_and_old_locators_stop_matching(harness: Harness) -> None:
    profile_id = await created(harness, ALIAS)
    await harness.syncer.sync(USER, profile_id)
    first = state_of(harness, profile_id)
    edited = BrandProfileUpdateRequest.model_validate({"pronunciations": [{"term": "Motionile", "spokenAs": "Motion"}]})
    await harness.service.update_profile(USER, profile_id, edited)
    profile = harness.world.profiles[profile_id]
    assert plan_for(entries_of(profile.pronunciations), profile.pronunciation_sync).dictionary is None
    assert await harness.syncer.sync(USER, profile_id) is SyncOutcome.SYNCED
    second = state_of(harness, profile_id)
    assert second.dictionary_id == first.dictionary_id
    assert second.version_id != first.version_id
    assert harness.dictionaries.calls[-1] == f"replace:{first.dictionary_id}"


class RacingDictionaries(FakePronunciationDictionaries):
    def __init__(self, profile: BrandProfile) -> None:
        super().__init__()
        self.profile = profile

    async def create(self, name: str, rules: Sequence[DictionaryRule]) -> DictionaryVersion:
        self.profile.pronunciations = [{"term": "Other", "spokenAs": "uther"}]
        return await super().create(name, rules)


async def test_a_result_for_entries_that_changed_meanwhile_is_discarded(harness: Harness) -> None:
    profile_id = await created(harness, ALIAS)
    racing = RacingDictionaries(harness.world.profiles[profile_id])
    syncer = PronunciationSyncer(
        harness.world.transaction, harness.world.profile_store, DictionaryTarget(racing, SYNC_MODEL), harness.clock
    )
    assert await syncer.sync(USER, profile_id) is SyncOutcome.STALE
    assert state_of(harness, profile_id).status == "pending"


async def test_ipa_only_entries_on_an_alias_model_need_no_dictionary(harness: Harness) -> None:
    profile_id = await created(harness, IPA_ONLY)
    assert await harness.syncer.sync(USER, profile_id) is SyncOutcome.EMPTY
    assert state_of(harness, profile_id).version_id is None
    assert harness.dictionaries.calls == []


async def test_a_rejected_push_is_recorded_and_retryable_errors_propagate(harness: Harness) -> None:
    profile_id = await created(harness, ALIAS)
    harness.dictionaries.failure = ProviderRejectedError("no", status_code=422)
    assert await harness.syncer.sync(USER, profile_id) is SyncOutcome.FAILED
    failed = state_of(harness, profile_id)
    assert (failed.status, failed.failure_code) == ("failed", "provider_rejected")
    harness.dictionaries.failure = ProviderUnavailableError("down", status_code=503)
    with pytest.raises(ProviderUnavailableError):
        await harness.syncer.sync(USER, profile_id)


async def test_without_a_dictionary_provider_nothing_is_synced() -> None:
    harness = build_harness(dictionaries_enabled=False)
    profile_id = await created(harness, ALIAS)
    assert harness.syncs == []
    assert (
        await PronunciationSyncer(harness.world.transaction, harness.world.profile_store, None, harness.clock).sync(
            USER, profile_id
        )
        is SyncOutcome.DISABLED
    )
