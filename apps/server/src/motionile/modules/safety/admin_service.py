from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.errors import ForbiddenError
from motionile.core.pagination import Cursor, CursorCodec, build_page
from motionile.engine.safety import (
    CHECKS_NEVER_RELAXED_IN_PRODUCTION,
    CheckType,
    Decision,
    SubjectType,
    fail_closed_json,
    thresholds_json,
)
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.safety.events import SafetyReviewResolved
from motionile.modules.safety.exceptions import (
    RestrictedReviewError,
    SafetyReviewNotFoundError,
    SafetyReviewResolvedError,
)
from motionile.modules.safety.ports import (
    AuditRecorder,
    ProviderInfo,
    Publisher,
    SafetySettingsStore,
    StoredSetting,
    StoreFactory,
)
from motionile.modules.safety.repository import Resolution, ReviewFilter, ReviewRow
from motionile.modules.safety.schemas import (
    CategoryDecisionCount,
    CheckDecisionCount,
    FailClosedView,
    ReviewStatus,
    SafetyHistoryItem,
    SafetyProvidersView,
    SafetyReviewDetail,
    SafetyReviewPage,
    SafetyReviewQuery,
    SafetyReviewSummary,
    SafetySettingsUpdate,
    SafetySettingsView,
    SafetySettingVersions,
    SafetyStatistics,
    SafetyUserView,
)
from motionile.modules.safety.thresholds import (
    DEFAULT_INJECTION_THRESHOLD_MILLI,
    DEFAULT_REVIEW_HOLD_HOURS,
    FAIL_CLOSED_KEY,
    INJECTION_MODEL_KEY,
    INJECTION_THRESHOLD_KEY,
    REVIEW_HOLD_KEY,
    SAFETY_SETTING_KEYS,
    THRESHOLDS_KEY,
    parse_injection_model,
    parse_integer,
    parse_switches,
    parse_thresholds,
)

HISTORY_LIMIT: Final = 20
CATEGORY_LIMIT: Final = 20
FLAGGED_WINDOW: Final = timedelta(days=90)
AUDIT_TARGET: Final = "safety_review"
REVIEW_STATUS_VALUES: Final[dict[str, ReviewStatus]] = {"open": "open", "approved": "approved", "rejected": "rejected"}

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Reviewer:
    user_id: UUID | None
    can_resolve_restricted: bool
    context: AuditContext | None


@dataclass(frozen=True, slots=True)
class SafetyAdminDeps:
    store: StoreFactory
    clock: Clock
    publish: Publisher
    audit: AuditRecorder
    settings: SafetySettingsStore
    providers: ProviderInfo
    production: bool


def summary_of(row: ReviewRow) -> SafetyReviewSummary:
    review, event = row.review, row.event
    return SafetyReviewSummary(
        id=review.id,
        status=REVIEW_STATUS_VALUES[review.status],
        check=CheckType(event.check_type),
        decision=Decision(event.decision),
        subject_type=SubjectType(review.subject_type),
        subject_id=review.subject_id,
        user_id=review.user_id,
        job_id=review.job_id,
        reason_code=event.reason_code,
        top_category=event.top_category,
        is_restricted=review.is_restricted,
        created_at=review.created_at,
        resolved_at=review.resolved_at,
    )


def version_of(stored: dict[str, StoredSetting], key: str) -> int:
    setting = stored.get(key)
    return setting.version if setting is not None else 1


def value_of(stored: dict[str, StoredSetting], key: str) -> object:
    setting = stored.get(key)
    return setting.value if setting is not None else None


def requested_changes(body: SafetySettingsUpdate) -> list[tuple[str, object, int]]:
    changes: list[tuple[str, object, int]] = []
    if body.thresholds is not None:
        changes.append((THRESHOLDS_KEY, thresholds_json(body.thresholds.value), body.thresholds.version))
    if body.fail_closed is not None:
        changes.append((FAIL_CLOSED_KEY, fail_closed_json(body.fail_closed.value.switches()), body.fail_closed.version))
    if body.injection_model is not None:
        changes.append((INJECTION_MODEL_KEY, body.injection_model.value, body.injection_model.version))
    if body.injection_threshold_milli is not None:
        changes.append(
            (INJECTION_THRESHOLD_KEY, body.injection_threshold_milli.value, body.injection_threshold_milli.version)
        )
    if body.review_hold_hours is not None:
        changes.append((REVIEW_HOLD_KEY, body.review_hold_hours.value, body.review_hold_hours.version))
    return changes


class SafetyAdmin:
    def __init__(self, deps: SafetyAdminDeps) -> None:
        self._deps = deps

    async def page(self, session: AsyncSession, query: SafetyReviewQuery, codec: CursorCodec) -> SafetyReviewPage:
        cursor = codec.decode(query.cursor) if query.cursor else None
        filters = ReviewFilter(
            status=query.status,
            check_type=query.check.value if query.check is not None else None,
            subject_type=query.subject_type.value if query.subject_type is not None else None,
        )
        rows = await self._deps.store(session).review_page(filters, cursor, query.limit)
        items, next_cursor = build_page(
            rows, limit=query.limit, codec=codec, key=lambda row: Cursor(row.review.created_at, row.review.id)
        )
        return SafetyReviewPage(items=[summary_of(row) for row in items], next_cursor=next_cursor)

    async def detail(self, session: AsyncSession, reviewer: Reviewer, review_id: UUID) -> SafetyReviewDetail:
        row = await self.row(session, review_id)
        await self.audit(session, reviewer, "safety.review.read", review_id, {"restricted": row.review.is_restricted})
        return await self.detail_of(session, row)

    async def resolve(
        self, session: AsyncSession, reviewer: Reviewer, review_id: UUID, *, approve: bool, notes: str | None
    ) -> SafetyReviewDetail:
        row = await self.row(session, review_id, lock=True)
        review = row.review
        if review.is_restricted and not reviewer.can_resolve_restricted:
            raise RestrictedReviewError
        status = "approved" if approve else "rejected"
        if review.status != "open":
            if review.status == status:
                return await self.detail_of(session, row)
            raise SafetyReviewResolvedError
        resolution = Resolution(status, reviewer.user_id, notes, self._deps.clock.now())
        if not await self._deps.store(session).resolve(review_id, resolution):
            raise SafetyReviewResolvedError
        review.status = resolution.status
        review.reviewer_id = resolution.reviewer_id
        review.notes = resolution.notes
        review.resolved_at = resolution.resolved_at
        self._deps.publish(
            session,
            SafetyReviewResolved(
                review_id=review.id,
                subject_type=review.subject_type,
                subject_id=review.subject_id,
                job_id=review.job_id,
                approved=approve,
            ),
        )
        await self.audit(
            session,
            reviewer,
            f"safety.review.{status}",
            review_id,
            {"subjectType": review.subject_type, "check": row.event.check_type, "restricted": review.is_restricted},
        )
        logger.info("safety.review_resolved", review_id=str(review_id), status=status)
        return await self.detail_of(session, row)

    async def statistics(self, session: AsyncSession, days: int) -> SafetyStatistics:
        until = self._deps.clock.now()
        since = until - timedelta(days=days)
        store = self._deps.store(session)
        return SafetyStatistics(
            since=since,
            until=until,
            checks=[
                CheckDecisionCount(check=CheckType(row.key), decision=Decision(row.decision), count=row.count)
                for row in await store.check_counts(since)
            ],
            categories=[
                CategoryDecisionCount(category=row.key, decision=Decision(row.decision), count=row.count)
                for row in await store.category_counts(since, CATEGORY_LIMIT)
            ],
            open_reviews=await store.open_reviews(),
            unavailable=await store.unavailable_events(since),
        )

    async def settings_view(self, session: AsyncSession) -> SafetySettingsView:
        stored = await self._deps.settings.values(session, SAFETY_SETTING_KEYS)
        providers = self._deps.providers
        locked = sorted(CHECKS_NEVER_RELAXED_IN_PRODUCTION) if self._deps.production else []
        return SafetySettingsView(
            thresholds=parse_thresholds(value_of(stored, THRESHOLDS_KEY)),
            fail_closed=FailClosedView.of(parse_switches(value_of(stored, FAIL_CLOSED_KEY))),
            injection_model=parse_injection_model(value_of(stored, INJECTION_MODEL_KEY)),
            injection_threshold_milli=parse_integer(
                value_of(stored, INJECTION_THRESHOLD_KEY), DEFAULT_INJECTION_THRESHOLD_MILLI
            ),
            review_hold_hours=parse_integer(value_of(stored, REVIEW_HOLD_KEY), DEFAULT_REVIEW_HOLD_HOURS),
            locked_checks=locked,
            versions=SafetySettingVersions(
                thresholds=version_of(stored, THRESHOLDS_KEY),
                fail_closed=version_of(stored, FAIL_CLOSED_KEY),
                injection_model=version_of(stored, INJECTION_MODEL_KEY),
                injection_threshold_milli=version_of(stored, INJECTION_THRESHOLD_KEY),
                review_hold_hours=version_of(stored, REVIEW_HOLD_KEY),
            ),
            providers=SafetyProvidersView(
                moderation=providers.moderation,
                moderation_model=providers.moderation_model,
                child_safety=providers.child_safety,
                child_safety_configured=providers.child_safety_configured,
            ),
        )

    async def update_settings(
        self, session: AsyncSession, reviewer: Reviewer, body: SafetySettingsUpdate
    ) -> SafetySettingsView:
        if reviewer.user_id is None:
            raise ForbiddenError(code="safety_settings_actor_required")
        changes = requested_changes(body)
        for key, value, version in changes:
            await self._deps.settings.update(session, key, value, version, reviewer.user_id)
        await self.audit(session, reviewer, "safety.settings.updated", None, {"keys": [key for key, _, _ in changes]})
        logger.info("safety.settings_updated", keys=[key for key, _, _ in changes])
        return await self.settings_view(session)

    async def row(self, session: AsyncSession, review_id: UUID, *, lock: bool = False) -> ReviewRow:
        row = await self._deps.store(session).review(review_id, lock=lock)
        if row is None:
            raise SafetyReviewNotFoundError
        return row

    async def detail_of(self, session: AsyncSession, row: ReviewRow) -> SafetyReviewDetail:
        review, event = row.review, row.event
        restricted = review.is_restricted
        user = await self.user_view(session, review.user_id) if review.user_id is not None else None
        return SafetyReviewDetail(
            **summary_of(row).model_dump(),
            provider=event.provider,
            model=event.model,
            category_scores={} if restricted else {key: float(value) for key, value in event.category_scores.items()},
            excerpt=None if restricted else event.excerpt,
            request_id=None if restricted else event.request_id,
            reviewer_id=review.reviewer_id,
            notes=review.notes,
            legal_hold_until=review.legal_hold_until,
            user=user,
        )

    async def user_view(self, session: AsyncSession, user_id: UUID) -> SafetyUserView:
        store = self._deps.store(session)
        history = await store.user_history(user_id, HISTORY_LIMIT)
        flagged = await store.user_flagged_count(user_id, self._deps.clock.now() - FLAGGED_WINDOW)
        return SafetyUserView(
            id=user_id,
            flagged_last_90_days=flagged,
            history=[
                SafetyHistoryItem(
                    id=event.id,
                    check=CheckType(event.check_type),
                    decision=Decision(event.decision),
                    subject_type=SubjectType(event.subject_type),
                    reason_code=event.reason_code,
                    created_at=event.created_at,
                )
                for event in history
            ],
        )

    async def audit(
        self,
        session: AsyncSession,
        reviewer: Reviewer,
        action: str,
        review_id: UUID | None,
        metadata: dict[str, object],
    ) -> None:
        await self._deps.audit(
            session,
            AuditEvent(
                action=action,
                actor_type=ActorType.ADMIN,
                actor_user_id=reviewer.user_id,
                target_type=AUDIT_TARGET if review_id is not None else "safety_settings",
                target_id=str(review_id) if review_id is not None else None,
                metadata=metadata,
            ),
            reviewer.context,
        )
