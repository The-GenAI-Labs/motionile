from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Final, Literal
from uuid import UUID

import structlog
from pydantic import Field, StringConstraints, ValidationError

from motionile.core.clock import Clock
from motionile.engine.ai.base import AiModel
from motionile.engine.audio.providers.base import ProviderError, ProviderNotFoundError
from motionile.engine.brand import Pronunciation
from motionile.engine.brand.pronunciation import (
    PROVIDER_IDENTIFIER,
    DictionaryLocator,
    DictionaryVersion,
    PronunciationDictionaries,
    PronunciationPlan,
    entries_sha256,
)
from motionile.modules.brand.repository import ProfileStoreFactory, Transaction

logger = structlog.get_logger(__name__)

DICTIONARY_NAME_PREFIX: Final = "motionile-brand-"
SHA256_PATTERN: Final = r"^[0-9a-f]{64}$"

type ProviderIdentifier = Annotated[str, StringConstraints(pattern=PROVIDER_IDENTIFIER)]
type FailureCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]


class PronunciationSyncState(AiModel):
    status: Literal["pending", "synced", "failed"]
    provider: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,39}$")]
    model: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    entries_sha256: Annotated[str, StringConstraints(pattern=SHA256_PATTERN)]
    dictionary_id: ProviderIdentifier | None = None
    version_id: ProviderIdentifier | None = None
    rules_count: Annotated[int, Field(ge=0)] = 0
    synced_at: datetime | None = None
    failure_code: FailureCode | None = None


class SyncOutcome(StrEnum):
    SYNCED = "synced"
    UNCHANGED = "unchanged"
    EMPTY = "empty"
    STALE = "stale"
    FAILED = "failed"
    MISSING = "missing"
    DISABLED = "disabled"


@dataclass(frozen=True, slots=True)
class DictionaryTarget:
    dictionaries: PronunciationDictionaries
    model: str


def entries_of(raw: Sequence[Mapping[str, Any]]) -> list[Pronunciation]:
    return [Pronunciation.model_validate(item) for item in raw]


def sync_state_of(raw: Mapping[str, Any]) -> PronunciationSyncState | None:
    if not raw:
        return None
    try:
        return PronunciationSyncState.model_validate(raw)
    except ValidationError:
        logger.warning("brand.pronunciation_sync_state_invalid")
        return None


def locator_for(entries: Sequence[Pronunciation], state: PronunciationSyncState | None) -> DictionaryLocator | None:
    if state is None or state.status != "synced" or state.provider != "elevenlabs":
        return None
    if state.dictionary_id is None or state.version_id is None or state.entries_sha256 != entries_sha256(entries):
        return None
    return DictionaryLocator(model=state.model, dictionary_id=state.dictionary_id, version_id=state.version_id)


def plan_for(entries: Sequence[Pronunciation], raw_state: Mapping[str, Any]) -> PronunciationPlan:
    return PronunciationPlan(entries=list(entries), dictionary=locator_for(entries, sync_state_of(raw_state)))


def pending_state(
    target: DictionaryTarget, entries: Sequence[Pronunciation], previous: Mapping[str, Any]
) -> dict[str, Any]:
    prior = sync_state_of(previous)
    state = PronunciationSyncState(
        status="pending",
        provider=target.dictionaries.provider,
        model=target.model,
        entries_sha256=entries_sha256(entries),
        dictionary_id=prior.dictionary_id if prior is not None else None,
    )
    return state.model_dump(mode="json")


def is_current(state: PronunciationSyncState, digest: str, model: str) -> bool:
    return state.status == "synced" and state.entries_sha256 == digest and state.model == model


def dictionary_name(profile_id: UUID) -> str:
    return f"{DICTIONARY_NAME_PREFIX}{profile_id}"


class PronunciationSyncer:
    def __init__(
        self,
        transaction: Transaction,
        store_factory: ProfileStoreFactory,
        target: DictionaryTarget | None,
        clock: Clock,
    ) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._target = target
        self._clock = clock

    @property
    def target(self) -> DictionaryTarget | None:
        return self._target

    async def sync(self, user_id: UUID, profile_id: UUID) -> SyncOutcome:
        target = self._target
        if target is None:
            return SyncOutcome.DISABLED
        async with self._transaction() as session:
            profile = await self._store_factory(session).get(user_id, profile_id)
            if profile is None:
                return SyncOutcome.MISSING
            entries = entries_of(profile.pronunciations)
            previous = sync_state_of(profile.pronunciation_sync)
        digest = entries_sha256(entries)
        if previous is not None and is_current(previous, digest, target.model):
            return SyncOutcome.UNCHANGED
        dictionary_id = previous.dictionary_id if previous is not None else None
        rule_set = target.dictionaries.rules_for(entries, target.model)
        if not rule_set.rules:
            state = self._state(target, digest, dictionary_id, None)
            return await self._store(user_id, profile_id, digest, state, SyncOutcome.EMPTY)
        try:
            version = await self._push(target, profile_id, dictionary_id, rule_set.rules)
        except ProviderError as error:
            if error.retryable:
                raise
            logger.warning("brand.pronunciation_sync_failed", code=error.code, profile_id=str(profile_id))
            failed = self._state(target, digest, dictionary_id, None).model_copy(
                update={"status": "failed", "failure_code": error.code}
            )
            return await self._store(user_id, profile_id, digest, failed, SyncOutcome.FAILED)
        state = self._state(target, digest, version.dictionary_id, version)
        return await self._store(user_id, profile_id, digest, state, SyncOutcome.SYNCED)

    async def _push(
        self, target: DictionaryTarget, profile_id: UUID, dictionary_id: str | None, rules: Sequence[Any]
    ) -> DictionaryVersion:
        dictionaries = target.dictionaries
        if dictionary_id is not None:
            try:
                return await dictionaries.replace_rules(dictionary_id, rules)
            except ProviderNotFoundError:
                logger.info("brand.pronunciation_dictionary_recreated", profile_id=str(profile_id))
        return await dictionaries.create(dictionary_name(profile_id), rules)

    def _state(
        self, target: DictionaryTarget, digest: str, dictionary_id: str | None, version: DictionaryVersion | None
    ) -> PronunciationSyncState:
        return PronunciationSyncState(
            status="synced",
            provider=target.dictionaries.provider,
            model=target.model,
            entries_sha256=digest,
            dictionary_id=dictionary_id,
            version_id=version.version_id if version is not None else None,
            rules_count=version.rules_count if version is not None else 0,
            synced_at=self._clock.now(),
        )

    async def _store(
        self, user_id: UUID, profile_id: UUID, digest: str, state: PronunciationSyncState, outcome: SyncOutcome
    ) -> SyncOutcome:
        async with self._transaction() as session:
            store = self._store_factory(session)
            profile = await store.get(user_id, profile_id, for_update=True)
            if profile is None:
                return SyncOutcome.MISSING
            if entries_sha256(entries_of(profile.pronunciations)) != digest:
                return SyncOutcome.STALE
            profile.pronunciation_sync = state.model_dump(mode="json")
            await store.save(profile)
        return outcome

    async def archive(self, dictionary_id: str) -> None:
        if self._target is not None:
            await self._target.dictionaries.archive(dictionary_id)
