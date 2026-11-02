import asyncio
from uuid import UUID

from tests.integration.memory.support import MemoryApi
from tests.integration.test_auth import csrf

from motionile.core.ids import new_id
from motionile.engine.ai.memory import UserText
from motionile.modules.memory.proposals import ProposalOrigin
from motionile.modules.memory.sources import JobUserTexts

QUERY = UserText("query", "How do tides work?")
FEEDBACK = UserText("feedback", "The pace was great for my grade nine class")
FIXTURE_CANDIDATE = "Prefers short explanations with one concrete example."


def one_job(user_id: UUID, *items: UserText) -> tuple[UUID, dict[UUID, JobUserTexts]]:
    job_id = new_id()
    return job_id, {job_id: JobUserTexts(user_id, list(items))}


async def stored(memory_api: MemoryApi, user_id: UUID) -> list[tuple[str, str, str, str | None]]:
    return [
        (row[0], row[1], row[2], row[3])
        for row in await memory_api.rows(
            "SELECT content, status, source, source_ref FROM memories WHERE user_id = :id ORDER BY created_at, id",
            id=user_id,
        )
    ]


async def test_a_finished_job_leaves_a_proposed_memory_with_its_vector_and_usage(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    job_id, texts = one_job(user_id, QUERY)

    created = await memory_api.proposer(texts).propose(job_id, ProposalOrigin.JOB)

    assert created == 1
    assert await stored(memory_api, user_id) == [(FIXTURE_CANDIDATE, "proposed", "job", str(job_id))]
    assert await memory_api.scalar(
        "SELECT embedding IS NOT NULL AND model IS NOT NULL FROM memories WHERE user_id = :id", id=user_id
    )
    stages = {
        row[0] for row in await memory_api.rows("SELECT stage FROM usage_records WHERE user_id = :id", id=user_id)
    }
    assert {"memory_extract", "embed"} <= stages


async def test_a_job_proposes_at_most_once_even_when_two_workers_race(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    job_id, texts = one_job(user_id, QUERY)
    proposer = memory_api.proposer(texts)

    results = await asyncio.gather(
        proposer.propose(job_id, ProposalOrigin.JOB), proposer.propose(job_id, ProposalOrigin.JOB)
    )
    later = await proposer.propose(job_id, ProposalOrigin.JOB)

    assert sorted(results) == [0, 1]
    assert later == 0
    assert len(await stored(memory_api, user_id)) == 1


async def test_a_user_with_memory_switched_off_gets_no_proposals(memory_api: MemoryApi) -> None:
    primary = memory_api.media.primary
    user_id = memory_api.media.primary_id
    current = (await primary.get("/v1/users/me/preferences")).json()

    await primary.put("/v1/users/me/preferences", json={**current, "memoryEnabled": False}, headers=csrf(primary))
    job_id, texts = one_job(user_id, QUERY)

    assert await memory_api.proposer(texts).propose(job_id, ProposalOrigin.JOB) == 0
    assert await stored(memory_api, user_id) == []
    assert await memory_api.scalar("SELECT count(*) FROM usage_records WHERE user_id = :id", id=user_id) == 0


async def test_a_rejected_memory_suppresses_the_same_candidate_next_time(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    await memory_api.seed(user_id, FIXTURE_CANDIDATE, status="rejected", source="job", source_ref="earlier")
    job_id, texts = one_job(user_id, QUERY)

    assert await memory_api.proposer(texts).propose(job_id, ProposalOrigin.JOB) == 0
    assert len(await stored(memory_api, user_id)) == 1


async def test_a_near_duplicate_of_an_active_memory_is_merged(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    await memory_api.seed(user_id, "Prefers short explanations with one concrete example")
    job_id, texts = one_job(user_id, QUERY)

    assert await memory_api.proposer(texts).propose(job_id, ProposalOrigin.JOB) == 0
    assert len(await stored(memory_api, user_id)) == 1


async def test_another_users_rejection_and_memories_do_not_affect_the_proposal(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    other_id = memory_api.media.other_id
    await memory_api.seed(other_id, FIXTURE_CANDIDATE, status="rejected", source="job")
    await memory_api.seed(other_id, FIXTURE_CANDIDATE)
    job_id, texts = one_job(user_id, QUERY)

    assert await memory_api.proposer(texts).propose(job_id, ProposalOrigin.JOB) == 1
    assert len(await stored(memory_api, other_id)) == 2


async def test_feedback_proposals_record_the_feedback_source(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    job_id, texts = one_job(user_id, QUERY, FEEDBACK)

    assert await memory_api.proposer(texts).propose(job_id, ProposalOrigin.FEEDBACK) == 1
    assert await stored(memory_api, user_id) == [(FIXTURE_CANDIDATE, "proposed", "feedback", str(job_id))]


async def test_proposals_stop_at_the_per_user_limit(memory_api: MemoryApi) -> None:
    user_id = memory_api.media.primary_id
    await memory_api.set_setting("memory.max_per_user", 10)
    for index in range(10):
        await memory_api.seed(user_id, f"Unrelated stored memory about topic {index}", embedded=False)
    job_id, texts = one_job(user_id, QUERY)

    assert await memory_api.proposer(texts).propose(job_id, ProposalOrigin.JOB) == 0


async def test_an_unknown_job_proposes_nothing(memory_api: MemoryApi) -> None:
    assert await memory_api.proposer({}).propose(new_id(), ProposalOrigin.JOB) == 0
