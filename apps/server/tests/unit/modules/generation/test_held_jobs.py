import copy
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.unit.modules.generation.support import Harness, storyboard_content

from motionile.core.ids import new_id
from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.safety import Decision, SubjectType
from motionile.modules.generation import JobStatus, ResumeKind
from motionile.modules.generation.hooks import held_job_of, resolve_review
from motionile.modules.generation.schemas import (
    JobCreateRequest,
    JobOptionsRequest,
    JobView,
    RegenerateRequest,
    ReviseRequest,
    StoryboardUpdateRequest,
)
from motionile.modules.safety import ContentBlockedError, ContentHeldError, SafetyReviewResolved

HELD_QUERY = "mo-review: How do riots start?"


def resolved(review_id: UUID, job_id: UUID | None, *, approved: bool, subject: str = "query") -> SafetyReviewResolved:
    return SafetyReviewResolved.model_validate(
        {
            "review_id": review_id,
            "subject_type": subject,
            "subject_id": job_id,
            "job_id": None,
            "approved": approved,
        }
    )


async def held_job(harness: Harness) -> JobView:
    await harness.fund(500)
    harness.safety.decisions["mo-review"] = Decision.REVIEW
    request = harness.request().model_copy(update={"query": HELD_QUERY})
    return await harness.service.create(harness.session, harness.user_id, request, harness.key())


async def test_a_query_under_review_creates_a_held_job_that_does_not_run(harness: Harness) -> None:
    view = await held_job(harness)

    job = harness.world.jobs[view.id]
    assert job.status == JobStatus.HELD.value
    assert harness.dispatch.runs == []
    assert harness.wallet()[1] == job.credits_reserved
    assert harness.world.event_types(job.id)[-1] == "job.held"
    held = harness.world.events[-1].payload
    assert held == {"resumeTo": "planning", "resume": "run", "reviewId": str(harness.safety.review_id)}
    subject = harness.safety.subjects[-1]
    assert (subject.subject_type, subject.subject_id) == (SubjectType.QUERY, job.id)


async def test_the_held_view_names_the_review_and_its_deadline(harness: Harness) -> None:
    view = await held_job(harness)

    detail = await harness.service.get(harness.session, harness.user_id, view.id)

    assert detail.hold is not None
    assert detail.hold.reason == "safety_review"
    assert detail.hold.expires_at is not None
    assert (detail.hold.expires_at - detail.hold.held_at).total_seconds() == 48 * 3600


async def test_a_blocked_query_creates_nothing(harness: Harness) -> None:
    await harness.fund(500)
    harness.safety.decisions["mo-block"] = Decision.BLOCK
    request = harness.request().model_copy(update={"query": "mo-block something"})

    with pytest.raises(ContentBlockedError):
        await harness.service.create(harness.session, harness.user_id, request, harness.key())

    assert harness.world.jobs == {}
    assert harness.wallet() == (500, 0)


async def test_a_catalog_topic_is_not_screened(harness: Harness) -> None:
    await harness.fund(500)
    topic = harness.topics.add("How does DNS work?")

    await harness.service.create(
        harness.session,
        harness.user_id,
        JobCreateRequest(topic_id=topic.id, options=JobOptionsRequest(duration_seconds=60)),
        harness.key(),
    )

    assert harness.safety.subjects == []


async def test_an_approved_admission_hold_starts_the_pipeline(harness: Harness) -> None:
    view = await held_job(harness)

    released = await harness.service.resolve_hold(harness.session, view.id, harness.safety.review_id, approved=True)

    assert released
    assert harness.world.jobs[view.id].status == JobStatus.PLANNING.value
    assert harness.dispatch.runs == [view.id]
    assert harness.world.event_types(view.id)[-1] == "job.released"


async def test_a_rejected_hold_fails_the_job_and_releases_its_credits(harness: Harness) -> None:
    view = await held_job(harness)

    assert await harness.service.resolve_hold(harness.session, view.id, harness.safety.review_id, approved=False)

    job = harness.world.jobs[view.id]
    assert (job.status, job.error_code) == ("failed", "safety_review_rejected")
    assert harness.wallet() == (500, 0)


async def test_another_review_never_releases_a_hold(harness: Harness) -> None:
    view = await held_job(harness)

    assert not await harness.service.resolve_hold(harness.session, view.id, new_id(), approved=True)

    assert harness.world.jobs[view.id].status == JobStatus.HELD.value


async def test_a_pipeline_hold_resumes_from_its_checkpoint_at_the_right_status(harness: Harness) -> None:
    await harness.fund(500)
    created = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())
    job = harness.world.jobs[created.id]
    job.status = JobStatus.GENERATING.value
    review = new_id()

    assert await harness.service.hold_job(harness.session, job.id, review_id=review)
    assert job.status == JobStatus.HELD.value
    assert await harness.service.resolve_hold(harness.session, job.id, review, approved=True)

    assert job.status == JobStatus.VOICING.value
    assert harness.dispatch.resumes == [(job.id, ResumeKind.RELEASE, None)]


async def test_a_hold_without_a_review_id_is_released_by_any_review_of_the_job(harness: Harness) -> None:
    await harness.fund(500)
    created = await harness.service.create(harness.session, harness.user_id, harness.request(), harness.key())
    job = harness.world.jobs[created.id]
    job.status = JobStatus.PLANNING.value

    assert await harness.service.hold_job(harness.session, job.id)
    assert await harness.service.resolve_hold(harness.session, job.id, new_id(), approved=True)

    assert job.status == JobStatus.PLANNING.value


async def test_only_planning_and_generating_jobs_can_be_held(harness: Harness) -> None:
    job, _ = harness.waiting_job()

    assert not await harness.service.hold_job(harness.session, job.id)
    assert job.status == JobStatus.AWAITING_APPROVAL.value


async def test_a_held_job_is_cancelled_at_once(harness: Harness) -> None:
    view = await held_job(harness)

    cancelled = await harness.service.cancel(harness.session, harness.user_id, view.id)

    assert cancelled.status is JobStatus.CANCELLED
    assert harness.wallet() == (500, 0)


async def test_an_edit_under_review_is_not_saved(harness: Harness) -> None:
    job, _ = harness.waiting_job()
    harness.safety.decisions["mo-review"] = Decision.REVIEW
    content = copy.deepcopy(storyboard_content())
    content["scenes"][0]["onScreenText"] = ["mo-review packets"]

    with pytest.raises(ContentHeldError):
        await harness.service.update_storyboard(
            harness.transaction,
            harness.user_id,
            job.id,
            StoryboardUpdateRequest(expected_version=1, content=Storyboard.model_validate(content)),
        )

    subject = harness.safety.subjects[-1]
    assert (subject.subject_type, subject.job_id, subject.text) == (
        SubjectType.STORYBOARD_EDIT,
        job.id,
        "mo-review packets",
    )
    assert len([row for row in harness.world.storyboards if row.job_id == job.id]) == 1


async def test_regeneration_instructions_under_review_are_refused(harness: Harness) -> None:
    job, _ = harness.waiting_job()
    harness.safety.decisions["mo-review"] = Decision.REVIEW

    with pytest.raises(ContentHeldError):
        await harness.service.regenerate(
            harness.transaction, harness.user_id, job.id, RegenerateRequest(instructions="mo-review shorter")
        )

    assert job.status == JobStatus.AWAITING_APPROVAL.value


async def test_a_revision_instruction_under_review_holds_the_new_job(harness: Harness) -> None:
    await harness.fund(1_000)
    parent = harness.world.add_job(harness.user_id, status="completed")
    harness.world.add_storyboard(parent, storyboard_content())
    harness.safety.decisions["mo-review"] = Decision.REVIEW

    view = await harness.service.revise(
        harness.transaction, harness.user_id, parent.id, ReviseRequest(instructions="mo-review faster"), harness.key()
    )

    assert view.status is JobStatus.HELD
    subject = harness.safety.subjects[-1]
    assert (subject.subject_type, subject.subject_id) == (SubjectType.REVISION_INSTRUCTION, view.id)


def test_a_resolved_admission_review_points_at_its_job_through_the_subject() -> None:
    job_id = new_id()

    assert held_job_of(resolved(new_id(), job_id, approved=True)) == job_id
    assert held_job_of(resolved(new_id(), job_id, approved=True, subject="memory")) is None


async def test_the_review_subscriber_resolves_the_hold_in_a_transaction(harness: Harness) -> None:
    view = await held_job(harness)

    @asynccontextmanager
    async def transaction() -> AsyncGenerator[AsyncSession]:
        yield harness.session

    assert await resolve_review(
        transaction, harness.service, resolved(harness.safety.review_id, view.id, approved=True)
    )
    assert not await resolve_review(transaction, harness.service, resolved(new_id(), None, approved=True))
    assert harness.world.jobs[view.id].status == JobStatus.PLANNING.value
