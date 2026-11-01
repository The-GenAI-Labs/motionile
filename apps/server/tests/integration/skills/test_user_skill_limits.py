import json
import time
from typing import Any
from uuid import UUID

from httpx import AsyncClient, Response
from tests.fakes.generation import job_options
from tests.integration.skills.conftest import UserSkillsApi
from tests.integration.skills.test_user_skills import DRAFT, SKILLS, create, draft
from tests.integration.test_auth import csrf

from motionile.core.ids import new_id
from motionile.modules.skills.user_repository import SqlUserSkillRepository

NOTES = {"path": "reference/notes.md", "content": "# Notes\n"}
LIMIT_KEYS = ("skills.max_versions_per_skill", "skills.max_bytes_per_user")
MEBIBYTE = 1_048_576


async def set_runtime(api: UserSkillsApi, key: str, value: int) -> None:
    resources = api.skills.media.resources
    await api.skills.execute(
        "INSERT INTO system_settings (key, value, version) VALUES (:key, CAST(:value AS jsonb), 1) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        key=key,
        value=json.dumps(value),
    )
    await resources.redis_store.delete(resources.redis_store.keys.key("platform.setting", key))


async def reset_runtime(api: UserSkillsApi) -> None:
    resources = api.skills.media.resources
    await api.skills.execute("DELETE FROM system_settings WHERE key LIKE 'skills.%'")
    for key in LIMIT_KEYS:
        await resources.redis_store.delete(resources.redis_store.keys.key("platform.setting", key))


async def save_version(client: AsyncClient, skill_id: str, **changes: Any) -> Response:
    body = draft(keepFiles=[NOTES["path"]], **changes)
    return await client.put(f"{SKILLS}/{skill_id}", json=body, headers=csrf(client))


async def test_a_save_past_the_version_cap_prunes_the_oldest_version_with_its_assets_and_objects(
    user_skills: UserSkillsApi,
) -> None:
    client = user_skills.skills.media.primary
    resources = user_skills.skills.media.resources
    skills = user_skills.skills
    await set_runtime(user_skills, "skills.max_versions_per_skill", 2)
    try:
        created = await create(client, draft(files=[NOTES]))
        await user_skills.scan_all()
        first_key = await skills.scalar("SELECT storage_key FROM assets WHERE kind = 'skill_file'")
        for index in range(2, 4):
            assert (await save_version(client, created["id"], body=f"# Pacing {index}\n")).status_code == 202
            await user_skills.scan_all()

        detail = (await client.get(f"{SKILLS}/{created['id']}")).json()

        assert [item["version"] for item in detail["versions"]] == [3, 2]
        assert detail["currentVersion"] == 3
        assert await skills.scalar("SELECT count(*) FROM skill_versions") == 2
        assert await skills.scalar("SELECT count(*) FROM skill_files") == 2
        assert await skills.scalar("SELECT count(*) FROM assets WHERE kind = 'skill_file'") == 2
        assert await resources.storage.exists(first_key) is False
    finally:
        await reset_runtime(user_skills)


async def test_the_pruning_query_keeps_the_current_pending_and_job_used_versions(user_skills: UserSkillsApi) -> None:
    client = user_skills.skills.media.primary
    resources = user_skills.skills.media.resources
    owner = user_skills.skills.media.primary_id
    skills = user_skills.skills
    created = await create(client, draft(files=[NOTES]))
    await user_skills.scan_all()
    for index in range(2, 5):
        assert (await save_version(client, created["id"], body=f"# Pacing {index}\n")).status_code == 202
        await user_skills.scan_all()
    assert (await save_version(client, created["id"], body="# Pacing 5\n")).status_code == 202
    versions = {row[0]: row[1] for row in await skills.rows("SELECT version, id FROM skill_versions")}
    job_id = new_id()
    await skills.execute(
        "INSERT INTO jobs (id, user_id, source, topic_id, query, options, status, credits_estimated, credits_reserved) "
        "VALUES (:id, :user, 'query', NULL, 'How do tides work?', CAST(:options AS jsonb), 'planning', 140, 140)",
        id=job_id,
        user=owner,
        options=json.dumps(job_options().model_dump(mode="json", by_alias=True)),
    )
    await skills.execute(
        "INSERT INTO job_skills (job_id, skill_version_id, selection) VALUES (:job, :version, 'pinned')",
        job=job_id,
        version=versions[1],
    )

    async with resources.database.transaction() as session:
        removed = await SqlUserSkillRepository(session).prune_versions(owner, UUID(created["id"]), 10)

    assert removed == [versions[2], versions[3]]
    remaining = await skills.rows("SELECT version FROM skill_versions ORDER BY version")
    assert [row[0] for row in remaining] == [1, 4, 5]


async def test_the_pruning_query_never_touches_another_users_skill(user_skills: UserSkillsApi) -> None:
    client = user_skills.skills.media.primary
    resources = user_skills.skills.media.resources
    stranger = user_skills.skills.media.other_id
    created = await create(client, draft(files=[NOTES]))
    await user_skills.scan_all()
    assert (await save_version(client, created["id"], body="# Pacing 2\n")).status_code == 202
    await user_skills.scan_all()

    async with resources.database.transaction() as session:
        removed = await SqlUserSkillRepository(session).prune_versions(stranger, UUID(created["id"]), 10)

    assert removed == []
    assert await user_skills.skills.scalar("SELECT count(*) FROM skill_versions") == 2


async def test_the_stored_bytes_count_every_version_and_file_of_one_user_only(user_skills: UserSkillsApi) -> None:
    client = user_skills.skills.media.primary
    resources = user_skills.skills.media.resources
    owner = user_skills.skills.media.primary_id
    stranger = user_skills.skills.media.other_id
    await create(client, draft(files=[{"path": "reference/big.md", "content": "x" * 20_000}]))
    await create(user_skills.skills.media.other, draft())

    async with resources.database.transaction() as session:
        store = SqlUserSkillRepository(session)
        used = await store.stored_bytes(owner)
        others = await store.stored_bytes(stranger)

    assert used == len(DRAFT["body"].encode()) + 20_000
    assert others == len(DRAFT["body"].encode())


async def test_a_save_over_the_byte_cap_is_refused_with_a_stable_code(user_skills: UserSkillsApi) -> None:
    client = user_skills.skills.media.primary
    await set_runtime(user_skills, "skills.max_bytes_per_user", 5 * MEBIBYTE)
    try:
        for index in range(5):
            response = await client.post(
                SKILLS,
                json=draft(
                    name=f"filler-skill-{index}",
                    files=[{"path": "reference/big.md", "content": chr(97 + index) * 900_000}],
                ),
                headers=csrf(client),
            )
            assert response.status_code == 201, response.text

        refused = await client.post(
            SKILLS,
            json=draft(name="one-too-many", files=[{"path": "reference/big.md", "content": "z" * 900_000}]),
            headers=csrf(client),
        )

        assert refused.status_code == 409
        assert refused.json()["code"] == "skill_storage_limit_reached"
    finally:
        await reset_runtime(user_skills)


async def test_the_file_lookup_includes_the_owner(user_skills: UserSkillsApi) -> None:
    client = user_skills.skills.media.primary
    resources = user_skills.skills.media.resources
    owner = user_skills.skills.media.primary_id
    stranger = user_skills.skills.media.other_id
    await create(client, draft(files=[NOTES]))
    version_id = await user_skills.skills.scalar("SELECT id FROM skill_versions")

    async with resources.database.transaction() as session:
        store = SqlUserSkillRepository(session)
        own = await store.files_of(owner, version_id)
        foreign = await store.files_of(stranger, version_id)

    assert [item.path for item in own] == ["reference/notes.md"]
    assert foreign == []


async def test_validation_and_export_answer_under_their_own_policy(user_skills: UserSkillsApi) -> None:
    client = user_skills.skills.media.primary
    created = await create(client)
    await user_skills.scan_all()

    exported = await client.get(f"{SKILLS}/{created['id']}/export")
    report = await client.post(f"{SKILLS}/validate/draft", json=draft(), headers=csrf(client))

    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/zip"
    assert report.status_code == 200
    assert report.json()["valid"] is True


async def test_a_pathological_reference_file_is_rejected_quickly_instead_of_stalling_the_api(
    user_skills: UserSkillsApi,
) -> None:
    client = user_skills.skills.media.primary
    nested = {"path": "reference/page.html", "content": "<div>" * 50_000}

    started = time.perf_counter()
    response = await client.post(f"{SKILLS}/validate/draft", json=draft(files=[nested]), headers=csrf(client))
    elapsed = time.perf_counter() - started

    assert response.status_code == 200
    report = response.json()
    assert report["valid"] is False
    assert [item["code"] for item in report["errors"]] == ["reference_too_deep"]
    assert elapsed < 5
