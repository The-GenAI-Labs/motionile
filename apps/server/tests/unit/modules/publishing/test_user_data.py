import json
from typing import Any, cast
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.publication_user_data import AccountStillReferencedError, InMemoryUserDataStore
from tests.fakes.publications import OTHER_USER, PublicationRig
from tests.fakes.publishing import USER
from tests.unit.modules.publishing.engine_support import create, funded_rig, started

from motionile.modules.publishing import hooks
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.hooks import HOOK_NAME, export_publishing, purge_publishing
from motionile.modules.users import export_registry, purge_registry

FORBIDDEN_KEYS = {
    "state",
    "ciphertext",
    "nonce",
    "key_version",
    "access_token",
    "refresh_token",
    "api_key",
    "token",
    "secret",
    "password",
    "reservation_id",
    "metadata",
    "token_expires_at",
}


def keys_of(value: Any) -> set[str]:
    if isinstance(value, dict):
        mapping = cast("dict[str, Any]", value)
        return set(mapping) | {key for item in mapping.values() for key in keys_of(item)}
    if isinstance(value, list):
        return {key for item in cast("list[Any]", value) for key in keys_of(item)}
    return set()


async def holding_rig() -> tuple[PublicationRig, UUID]:
    rig, view = await started(
        (Platform.YOUTUBE, Platform.DEVTO), prices={Platform.YOUTUBE: 3, Platform.DEVTO: 2}, aspect="16:9"
    )
    return rig, view.id


async def test_the_hooks_are_registered_with_the_users_registries() -> None:
    assert HOOK_NAME in purge_registry.names()
    with pytest.raises(ValueError, match="exporter 'publishing' already exists"):
        export_registry.register(HOOK_NAME, hooks.export_user_publishing)


async def test_a_purge_releases_the_reservations_then_deletes_publications_before_accounts() -> None:
    rig, publication_id = await holding_rig()
    store = InMemoryUserDataStore(rig.world)
    assert await rig.wallet() == (1_000, 5)

    await purge_publishing(store, rig.deps.credits, AsyncSession(), USER)

    assert store.calls == ["delete_publications", "delete_accounts"]
    assert await rig.wallet() == (1_000, 0)
    assert publication_id not in rig.world.publications
    assert rig.world.targets == {}
    assert rig.world.accounts == {}
    assert rig.world.credentials == {}
    assert {reservation.status for reservation in rig.credit_store.reservations.values()} == {"released"}


async def test_deleting_accounts_before_the_publications_would_break_the_foreign_key() -> None:
    rig, _ = await holding_rig()
    store = InMemoryUserDataStore(rig.world)

    with pytest.raises(AccountStillReferencedError):
        await store.delete_accounts(USER)


async def test_a_purge_leaves_other_users_publications_accounts_and_reservations_alone() -> None:
    rig, _ = await holding_rig()
    await rig.grant(OTHER_USER, 100)
    rig.runtime.credits[Platform.YOUTUBE] = 7
    job = rig.add_job(OTHER_USER)
    account = rig.add_account(Platform.YOUTUBE, user_id=OTHER_USER)
    other = await create(rig, job, [account], user_id=OTHER_USER, aspect="16:9")
    await rig.flow.publish(OTHER_USER, other.id)
    store = InMemoryUserDataStore(rig.world)

    await purge_publishing(store, rig.deps.credits, AsyncSession(), USER)

    assert await rig.wallet() == (1_000, 0)
    assert await rig.wallet(OTHER_USER) == (100, 7)
    assert list(rig.world.publications) == [other.id]
    assert list(rig.world.accounts) == [account]


async def test_a_purge_of_a_user_without_publishing_data_changes_nothing() -> None:
    rig = await funded_rig()
    store = InMemoryUserDataStore(rig.world)

    await purge_publishing(store, rig.deps.credits, AsyncSession(), USER)

    assert await rig.wallet() == (1_000, 0)
    assert store.calls == ["delete_publications", "delete_accounts"]


async def test_the_export_lists_accounts_publications_and_targets_with_their_outcomes() -> None:
    rig, publication_id = await holding_rig()
    published, failed = list(rig.world.targets.values())
    published.status = "published"
    published.published_at = rig.clock.now()
    published.external_url = "https://youtube.example/watch?v=abc"
    published.external_post_id = "abc"
    published.caption = "A caption"
    published.article = {"markdown": "## Heading", "html": "<h2>Heading</h2>"}
    failed.status = "failed"
    failed.last_error_code = "rejected_by_platform"
    failed.error_class = "rejected"

    exported = await export_publishing(InMemoryUserDataStore(rig.world), USER)

    publications = exported["publications"]
    assert [item["id"] for item in publications] == [str(publication_id)]
    targets = {item["id"]: item for item in publications[0]["targets"]}
    assert targets[str(published.id)]["external_url"] == "https://youtube.example/watch?v=abc"
    assert targets[str(published.id)]["article"] == {"markdown": "## Heading", "html": "<h2>Heading</h2>"}
    assert targets[str(published.id)]["caption"] == "A caption"
    assert targets[str(published.id)]["status"] == "published"
    assert targets[str(published.id)]["published_at"] is not None
    assert targets[str(failed.id)]["status"] == "failed"
    assert targets[str(failed.id)]["last_error_code"] == "rejected_by_platform"
    assert {item["handle"] for item in exported["accounts"]} == {"@youtube", "@devto"}
    assert all(item["created_at"] and item["updated_at"] for item in exported["accounts"])


async def test_the_export_carries_no_credential_state_or_secret_shaped_value() -> None:
    rig, _ = await holding_rig()
    for target in rig.world.targets.values():
        target.state = {"upload_url": "https://upload.example/session-SECRETSESSION", "access_token": "TOKEN-SECRET"}
        target.reservation_id = None
    store = InMemoryUserDataStore(rig.world)

    exported = await export_publishing(store, USER)

    dumped = json.dumps(exported)
    assert not keys_of(exported) & FORBIDDEN_KEYS
    assert "SECRET" not in dumped
    assert "token-" not in dumped
    for account_id, credential in rig.world.credentials.items():
        assert credential.ciphertext.hex() not in dumped
        assert str(account_id) in dumped


async def test_the_export_holds_only_the_requesting_users_data() -> None:
    rig, _ = await holding_rig()
    other_account = rig.add_account(Platform.YOUTUBE, user_id=OTHER_USER, external_id="CANARY-OTHER")

    exported = await export_publishing(InMemoryUserDataStore(rig.world), OTHER_USER)

    assert [item["id"] for item in exported["accounts"]] == [str(other_account)]
    assert exported["publications"] == []
    assert "CANARY-OTHER" not in json.dumps(await export_publishing(InMemoryUserDataStore(rig.world), USER))
