from dataclasses import replace
from uuid import uuid4

import pytest
from tests.fakes.memory import DEFAULT_LIMITS
from tests.unit.modules.memory.support import JOB, OTHER, USER, build_harness, extraction

from motionile.engine.ai.llm.models import LlmUnavailableError
from motionile.engine.ai.memory import UserText, cosine_similarity
from motionile.modules.memory.proposals import ProposalOrigin
from motionile.modules.memory.sources import JobUserTexts

QUERY = UserText("query", "How do tides work?")
REVISION = UserText("revision", "Please use simpler examples for my grade nine class")
FEEDBACK = UserText("feedback", "The pace was perfect for my students")
EXISTING = "Likes short clear sentences with concrete examples"
NEAR_DUPLICATE = "Likes short clear sentences with concrete examples always"


async def test_a_job_proposes_the_extracted_candidates_as_proposed_memories() -> None:
    harness = build_harness(extraction("Teaches a grade nine class.", "Prefers simple examples."))
    harness.with_texts(QUERY, REVISION)

    created = await harness.proposer.propose(JOB, ProposalOrigin.JOB)

    assert created == 2
    rows = harness.world.of(USER)
    assert [(row.content, row.status, row.source, row.source_ref) for row in rows] == [
        ("Teaches a grade nine class.", "proposed", "job", str(JOB)),
        ("Prefers simple examples.", "proposed", "job", str(JOB)),
    ]
    assert all(row.embedding is not None and row.model == harness.embedder.model for row in rows)


async def test_user_text_reaches_the_model_inside_delimited_blocks() -> None:
    harness = build_harness(extraction("Prefers simple examples."))
    harness.with_texts(QUERY, REVISION)

    await harness.proposer.propose(JOB, ProposalOrigin.JOB)

    (call,) = harness.client.calls
    blocks = [str(block) for block in call.user_blocks]
    assert any(block.startswith("<user_query>") for block in blocks)
    assert any(block.startswith("<revision_instructions>") for block in blocks)
    assert all("How do tides work?" not in block for block in call.system_blocks)


async def test_usage_is_attributed_to_the_user_but_not_charged_to_the_job_budget() -> None:
    harness = build_harness(extraction("Prefers simple examples."))
    harness.with_texts(QUERY)

    await harness.proposer.propose(JOB, ProposalOrigin.JOB)

    assert harness.ledger.records
    assert all(record.context.user_id == USER and record.context.job_id is None for record in harness.ledger.records)


async def test_a_job_proposes_at_most_once() -> None:
    harness = build_harness(extraction("Prefers simple examples."), extraction("Teaches grade nine."))
    harness.with_texts(QUERY)

    first = await harness.proposer.propose(JOB, ProposalOrigin.JOB)
    second = await harness.proposer.propose(JOB, ProposalOrigin.JOB)

    assert (first, second) == (1, 0)
    assert len(harness.world.of(USER)) == 1
    assert len(harness.client.calls) == 1


async def test_a_job_whose_user_switched_memory_off_proposes_nothing() -> None:
    harness = build_harness()
    harness.with_texts(QUERY)
    harness.world.disabled.add(USER)

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 0

    assert harness.client.calls == []
    assert harness.ledger.records == []


async def test_an_unknown_job_proposes_nothing() -> None:
    harness = build_harness()

    assert await harness.proposer.propose(uuid4(), ProposalOrigin.JOB) == 0


async def test_the_proposal_cap_per_job_comes_from_the_settings() -> None:
    harness = build_harness(
        extraction("One a.", "Two b.", "Three c."), limits=replace(DEFAULT_LIMITS, proposals_per_job=2)
    )
    harness.with_texts(QUERY)

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 2


async def test_a_zero_cap_disables_proposals() -> None:
    harness = build_harness(limits=replace(DEFAULT_LIMITS, proposals_per_job=0))
    harness.with_texts(QUERY)

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 0
    assert harness.client.calls == []


async def test_sensitive_candidates_are_never_stored() -> None:
    harness = build_harness(extraction("Her phone number is +91 98765 43210.", "Has been diagnosed with asthma."))
    harness.with_texts(QUERY)

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 0
    assert harness.world.of(USER) == []


async def test_feedback_origin_uses_only_feedback_text_and_records_the_source() -> None:
    harness = build_harness(extraction("Values a steady pace."))
    harness.with_texts(QUERY, FEEDBACK)

    created = await harness.proposer.propose(JOB, ProposalOrigin.FEEDBACK)

    assert created == 1
    (row,) = harness.world.of(USER)
    assert (row.source, row.source_ref, row.status) == ("feedback", str(JOB), "proposed")
    blocks = [str(block) for block in harness.client.calls[0].user_blocks]
    assert any(block.startswith("<feedback_comment>") for block in blocks)
    assert not any(block.startswith("<user_query>") for block in blocks)


async def test_job_origin_ignores_feedback_text() -> None:
    harness = build_harness()
    harness.with_texts(FEEDBACK)

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 0
    assert harness.client.calls == []


async def test_job_and_feedback_proposals_are_independent() -> None:
    harness = build_harness(extraction("Teaches grade nine."), extraction("Values a steady pace."))
    harness.with_texts(QUERY, FEEDBACK)

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 1
    assert await harness.proposer.propose(JOB, ProposalOrigin.FEEDBACK) == 1


async def test_a_near_duplicate_of_an_active_memory_is_merged() -> None:
    harness = build_harness(extraction(NEAR_DUPLICATE))
    harness.with_texts(QUERY)
    await harness.embedded(USER, EXISTING)
    assert cosine_similarity(await harness.vector_of(EXISTING), await harness.vector_of(NEAR_DUPLICATE)) > 0.92

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 0
    assert len(harness.world.of(USER)) == 1


async def test_a_near_duplicate_of_a_pending_proposal_is_merged() -> None:
    harness = build_harness(extraction(NEAR_DUPLICATE))
    harness.with_texts(QUERY)
    await harness.embedded(USER, EXISTING, status="proposed", source="job")

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 0


async def test_an_exact_text_match_is_merged_even_without_an_embedding() -> None:
    harness = build_harness(extraction("Prefers simple examples."))
    harness.with_texts(QUERY)
    harness.world.add(USER, "prefers  SIMPLE examples.")

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 0


async def test_anything_similar_to_a_rejected_memory_is_suppressed() -> None:
    harness = build_harness(extraction(NEAR_DUPLICATE))
    harness.with_texts(QUERY)
    await harness.embedded(USER, EXISTING, status="rejected", source="job")

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 0
    assert len(harness.world.of(USER)) == 1


async def test_a_rejected_memory_of_another_user_suppresses_nothing() -> None:
    harness = build_harness(extraction(NEAR_DUPLICATE))
    harness.with_texts(QUERY)
    await harness.embedded(OTHER, EXISTING, status="rejected", source="job")
    await harness.embedded(OTHER, EXISTING)

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 1


async def test_candidates_that_resemble_each_other_are_stored_once() -> None:
    harness = build_harness(extraction(EXISTING, NEAR_DUPLICATE))
    harness.with_texts(QUERY)

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 1


async def test_a_dissimilar_candidate_is_kept() -> None:
    harness = build_harness(extraction("Teaches a grade nine chemistry class."))
    harness.with_texts(QUERY)
    await harness.embedded(USER, EXISTING)

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 1


async def test_proposals_stop_at_the_per_user_limit() -> None:
    harness = build_harness(extraction("One a.", "Two b.", "Three c."), limits=replace(DEFAULT_LIMITS, max_per_user=2))
    harness.with_texts(QUERY)
    harness.world.add(USER, "Existing memory.")

    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 1


async def test_a_provider_outage_leaves_no_rows_so_the_task_can_retry() -> None:
    harness = build_harness(LlmUnavailableError(), extraction("Prefers simple examples."))
    harness.with_texts(QUERY)

    with pytest.raises(LlmUnavailableError):
        await harness.proposer.propose(JOB, ProposalOrigin.JOB)

    assert harness.world.of(USER) == []
    assert await harness.proposer.propose(JOB, ProposalOrigin.JOB) == 1


async def test_proposals_are_stored_for_the_owner_of_the_job_only() -> None:
    harness = build_harness(extraction("Prefers simple examples."))
    harness.texts[JOB] = JobUserTexts(OTHER, [QUERY])

    await harness.proposer.propose(JOB, ProposalOrigin.JOB)

    assert harness.world.of(USER) == []
    assert len(harness.world.of(OTHER)) == 1


async def test_proposals_take_the_per_user_and_per_origin_locks() -> None:
    harness = build_harness(extraction("Prefers simple examples."))
    harness.with_texts(QUERY)

    await harness.proposer.propose(JOB, ProposalOrigin.JOB)

    assert f"origin:{USER}:job:{JOB}" in harness.world.locks
    assert f"quota:{USER}" in harness.world.locks
