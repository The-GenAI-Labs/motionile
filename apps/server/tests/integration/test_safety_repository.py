import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from tests.integration.safety_support import make_user

from motionile.core.ids import new_id
from motionile.modules.retention import DELETE_RULES
from motionile.modules.retention.repository import SqlRetentionRepository
from motionile.modules.safety import ModerationEvent, SafetyReview
from motionile.modules.safety.repository import NewEvent, NewReview, Resolution, ReviewFilter, SqlSafetyRepository
from motionile.modules.users import User

NOW = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)
RULES = {rule.name: rule for rule in DELETE_RULES}
DIGEST = hashlib.sha256(b"content").digest()


def new_event(  # noqa: PLR0913
    user_id: UUID | None,
    *,
    check: str = "moderation",
    decision: str = "allow",
    subject_id: UUID | None = None,
    reason_code: str | None = None,
    top_category: str | None = None,
) -> NewEvent:
    return NewEvent(
        id=new_id(),
        user_id=user_id,
        job_id=None,
        subject_type="memory",
        subject_id=subject_id,
        check_type=check,
        provider="fake",
        model="fake-moderation",
        decision=decision,
        reason_code=reason_code,
        top_category=top_category,
        content_sha256=DIGEST,
        latency_ms=3,
        category_scores={"hate": 0.4},
    )


def review_for(event: NewEvent, *, restricted: bool = False, hold: datetime | None = None) -> NewReview:
    return NewReview(
        id=new_id(),
        event_id=event.id,
        user_id=event.user_id,
        job_id=None,
        subject_type=event.subject_type,
        subject_id=event.subject_id,
        is_restricted=restricted,
        legal_hold_until=hold,
    )


async def insert_at(session: AsyncSession, created_at: datetime, *events: NewEvent) -> None:
    for event in events:
        session.add(
            ModerationEvent(
                id=event.id,
                user_id=event.user_id,
                subject_type=event.subject_type,
                subject_id=event.subject_id,
                check_type=event.check_type,
                provider=event.provider,
                model=event.model,
                decision=event.decision,
                reason_code=event.reason_code,
                content_sha256=event.content_sha256,
                latency_ms=event.latency_ms,
                created_at=created_at,
            )
        )
    await session.flush()


async def test_events_and_reviews_round_trip_with_filters_and_history(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    user = await make_user(session)
    store = SqlSafetyRepository(session)
    allowed = new_event(user)
    flagged = new_event(
        user, decision="review", subject_id=new_id(), reason_code="moderation_hate", top_category="hate"
    )
    await store.insert_events([allowed, flagged])
    review = review_for(flagged)
    await store.insert_review(review)

    page = await store.review_page(ReviewFilter(status="open", check_type="moderation"), None, 10)
    row = await store.review(review.id, lock=True)

    assert [item.review.id for item in page] == [review.id]
    assert row is not None
    assert row.event.reason_code == "moderation_hate"
    assert await store.review_page(ReviewFilter(check_type="injection"), None, 10) == []
    assert [event.id for event in await store.user_history(user, 10)][-1] in {allowed.id, flagged.id}
    assert await store.user_flagged_count(user, NOW - timedelta(days=90)) == 1
    assert await store.visible_users([user, new_id()]) == {user}
    assert await store.visible_jobs([new_id()]) == set()


async def test_resolution_is_conditional_and_excludes_until_approved(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    user = await make_user(session)
    store = SqlSafetyRepository(session)
    held_subject, blocked_subject = new_id(), new_id()
    held = new_event(user, decision="review", subject_id=held_subject)
    blocked = new_event(user, decision="block", subject_id=blocked_subject)
    await store.insert_events([held, blocked])
    review = review_for(held)
    await store.insert_review(review)

    before = await store.excluded("memory", [held_subject, blocked_subject, new_id()])
    resolution = Resolution("approved", None, "fine", NOW)
    first = await store.resolve(review.id, resolution)
    second = await store.resolve(review.id, resolution)
    after = await store.excluded("memory", [held_subject, blocked_subject])

    assert before == {held_subject, blocked_subject}
    assert (first, second) == (True, False)
    assert after == {blocked_subject}


async def test_statistics_group_by_check_decision_and_category(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    user = await make_user(session)
    store = SqlSafetyRepository(session)
    since = datetime.now(UTC) - timedelta(days=1)
    await store.insert_events(
        [
            new_event(user, decision="block", top_category="hate"),
            new_event(user, decision="block", top_category="hate"),
            new_event(user, check="injection", decision="review", top_category="malicious"),
            new_event(user, decision="block", reason_code="safety_unavailable"),
        ]
    )

    checks = {(row.key, row.decision): row.count for row in await store.check_counts(since)}
    categories = [(row.key, row.decision, row.count) for row in await store.category_counts(since, 5)]

    assert checks[("moderation", "block")] >= 3
    assert checks[("injection", "review")] >= 1
    assert ("hate", "block", 2) in categories
    assert await store.unavailable_events(since) >= 1


async def test_moderation_events_are_append_only(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    user = await make_user(session)
    event = new_event(user)
    await SqlSafetyRepository(session).insert_events([event])

    with pytest.raises(DBAPIError):
        async with session.begin_nested():
            await session.execute(
                update(ModerationEvent).where(ModerationEvent.id == event.id).values(decision="block")
            )


async def test_a_restricted_review_needs_its_legal_hold_flag(rolled_back_session: AsyncSession) -> None:
    session = rolled_back_session
    user = await make_user(session)
    event = new_event(user, check="child_safety", decision="block")
    await SqlSafetyRepository(session).insert_events([event])

    with pytest.raises(DBAPIError):
        async with session.begin_nested():
            await SqlSafetyRepository(session).insert_review(review_for(event, hold=NOW + timedelta(days=180)))


async def test_retention_purges_old_rows_and_keeps_open_held_and_recent_ones(
    rolled_back_session: AsyncSession,
) -> None:
    session = rolled_back_session
    user = await make_user(session)
    store = SqlSafetyRepository(session)
    old_allow = new_event(user)
    recent_allow = new_event(user)
    old_resolved = new_event(user, decision="review")
    old_open = new_event(user, decision="review")
    held_match = new_event(user, check="child_safety", decision="block", reason_code="child_safety_match")
    await insert_at(session, NOW - timedelta(days=91), old_allow)
    await insert_at(session, NOW - timedelta(days=89), recent_allow)
    await insert_at(session, NOW - timedelta(days=402), old_resolved, old_open, held_match)
    resolved_review = review_for(old_resolved)
    open_review = review_for(old_open)
    held_review = review_for(held_match, restricted=True, hold=NOW + timedelta(days=30))
    for review in (resolved_review, open_review, held_review):
        await store.insert_review(review)
    await store.resolve(resolved_review.id, Resolution("rejected", None, None, NOW - timedelta(days=401)))
    await store.resolve(held_review.id, Resolution("rejected", None, None, NOW - timedelta(days=401)))

    retention = SqlRetentionRepository(session)
    for name in ("safety_reviews", "moderation_events_allowed", "moderation_events_flagged"):
        await retention.delete_batch(RULES[name], NOW)

    events = set(await session.scalars(select(ModerationEvent.id).where(ModerationEvent.user_id == user)))
    reviews = set(await session.scalars(select(SafetyReview.id).where(SafetyReview.user_id == user)))
    assert events == {recent_allow.id, old_open.id, held_match.id}
    assert reviews == {open_review.id, held_review.id}

    with pytest.raises(DBAPIError, match="under legal hold"):
        async with session.begin_nested():
            await session.execute(delete(SafetyReview).where(SafetyReview.id == held_review.id))
    await session.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
    await session.execute(
        update(SafetyReview).where(SafetyReview.id == held_review.id).values(legal_hold_until=NOW - timedelta(days=1))
    )
    for name in ("safety_reviews", "moderation_events_flagged"):
        await retention.delete_batch(RULES[name], NOW)
    survivors = set(await session.scalars(select(ModerationEvent.id).where(ModerationEvent.user_id == user)))
    assert held_match.id not in survivors
    assert old_open.id in survivors


async def test_a_user_with_a_review_under_legal_hold_cannot_be_deleted_by_a_cascade(
    rolled_back_session: AsyncSession,
) -> None:
    session = rolled_back_session
    user = await make_user(session)
    match = new_event(user, check="child_safety", decision="block", reason_code="child_safety_match")
    await insert_at(session, NOW, match)
    await SqlSafetyRepository(session).insert_review(review_for(match, restricted=True, hold=NOW + timedelta(days=180)))

    with pytest.raises(DBAPIError):
        async with session.begin_nested():
            await session.execute(delete(User).where(User.id == user))

    events = set(await session.scalars(select(ModerationEvent.id).where(ModerationEvent.user_id == user)))
    assert events == {match.id}
