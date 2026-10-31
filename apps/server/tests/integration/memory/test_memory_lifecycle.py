from typing import Any, cast

from tests.integration.memory.support import MemoryApi
from tests.integration.test_auth import csrf

from motionile.modules.memory.hooks import HOOK_NAME
from motionile.modules.users import export_registry, purge_registry


async def test_the_hooks_are_registered_with_the_users_registries() -> None:
    assert HOOK_NAME in purge_registry.names()


async def test_the_export_lists_every_status_of_the_user_and_nothing_of_another(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    await memory_api.seed(user_id, "Active one.")
    await memory_api.seed(user_id, "Proposed one.", status="proposed", source="job", source_ref="job-1")
    await memory_api.seed(user_id, "Rejected one.", status="rejected", source="feedback", embedded=False)
    await memory_api.seed(memory_api.media.other_id, "CANARY-OTHER belongs to someone else.")

    async with memory_api.database.transaction() as session:
        exported = await export_registry.export(session, user_id)

    records = cast("list[dict[str, Any]]", exported[HOOK_NAME])
    assert {(record["content"], record["status"]) for record in records} == {
        ("Active one.", "active"),
        ("Proposed one.", "proposed"),
        ("Rejected one.", "rejected"),
    }
    assert all("embedding" not in record for record in records)
    assert "CANARY-OTHER" not in str(exported)


async def test_the_preferences_export_carries_the_new_switches(memory_api: MemoryApi) -> None:
    primary = memory_api.media.primary
    current = (await primary.get("/v1/users/me/preferences")).json()

    await primary.put("/v1/users/me/preferences", json={**current, "webSearchDefault": "on"}, headers=csrf(primary))

    async with memory_api.database.transaction() as session:
        exported = await export_registry.export(session, memory_api.media.primary_id)

    preferences = cast("dict[str, Any]", exported["preferences"])
    assert preferences["memory_enabled"] is True
    assert preferences["web_search_default"] == "on"


async def test_a_purge_deletes_every_memory_of_the_user_including_rejected_ones(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    other_id = memory_api.media.other_id
    await memory_api.seed(user_id, "Active one.")
    await memory_api.seed(user_id, "Proposed one.", status="proposed", source="job")
    await memory_api.seed(user_id, "Rejected one.", status="rejected", source="job")
    await memory_api.seed(other_id, "Not yours.")

    async with memory_api.database.transaction() as session:
        await purge_registry.run(memory_api.media.resources, session, user_id)

    assert await memory_api.scalar("SELECT count(*) FROM memories WHERE user_id = :id", id=user_id) == 0
    assert await memory_api.scalar("SELECT count(*) FROM memories WHERE user_id = :id", id=other_id) == 1
