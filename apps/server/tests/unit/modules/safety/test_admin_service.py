from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.safety_core import AuditLog, MemorySettings, SafetyHarness

from motionile.core.clock import FrozenClock
from motionile.core.errors import ConflictError, ForbiddenError
from motionile.core.ids import new_id
from motionile.core.pagination import CursorCodec
from motionile.engine.safety import (
    DEFAULT_FAIL_CLOSED,
    DEFAULT_MODERATION_THRESHOLDS,
    CheckType,
    ImageSubject,
    SubjectType,
    TextSubject,
    fail_closed_json,
    thresholds_json,
)
from motionile.engine.safety.child_safety import fake_marker
from motionile.engine.safety.injection.fake import AMBIGUOUS_MARKER
from motionile.modules.safety import Reviewer, SafetyAdmin, SafetyReviewResolved
from motionile.modules.safety.admin_service import SafetyAdminDeps
from motionile.modules.safety.exceptions import (
    RestrictedReviewError,
    SafetyReviewNotFoundError,
    SafetyReviewResolvedError,
)
from motionile.modules.safety.ports import ProviderInfo, StoredSetting
from motionile.modules.safety.schemas import (
    FailClosedUpdate,
    FailClosedView,
    InjectionThresholdUpdate,
    SafetyReviewQuery,
    SafetySettingsUpdate,
    ThresholdsUpdate,
)

USER = new_id()
ADMIN = new_id()
CODEC = CursorCodec(b"s" * 32)
REVIEWER = Reviewer(user_id=ADMIN, can_resolve_restricted=False, context=None)
SUPER = Reviewer(user_id=ADMIN, can_resolve_restricted=True, context=None)
PROVIDERS = ProviderInfo("fake", "omni-moderation-2024-09-26", "fake", child_safety_configured=True)


class World:
    def __init__(self, *, production: bool = False) -> None:
        self.session = AsyncSession()
        self.safety = SafetyHarness()
        self.safety.world.users.add(USER)
        self.audit = AuditLog()
        self.settings = MemorySettings()
        self.admin = SafetyAdmin(
            SafetyAdminDeps(
                store=self.safety.world.store,
                clock=self.safety.world.clock,
                publish=self.safety.publisher,
                audit=self.audit,
                settings=self.settings,
                providers=PROVIDERS,
                production=production,
            )
        )

    async def held_memory(self) -> UUID:
        verdict = await self.safety.service().check_text(
            TextSubject(SubjectType.MEMORY, f"Remember my style {AMBIGUOUS_MARKER}", USER, subject_id=new_id())
        )
        assert verdict.review_id is not None
        return verdict.review_id

    async def matched_upload(self) -> UUID:
        verdict = await self.safety.service().check_image(
            ImageSubject(SubjectType.AVATAR, USER), b"avatar " + fake_marker("hash_match"), "image/png"
        )
        assert verdict.review_id is not None
        return verdict.review_id

    def advance(self, minutes: int) -> None:
        clock = self.safety.world.clock
        assert isinstance(clock, FrozenClock)
        clock.advance(timedelta(minutes=minutes))


async def test_reviews_are_listed_newest_first_with_filters_and_cursors() -> None:
    world = World()
    first = await world.held_memory()
    world.advance(1)
    second = await world.held_memory()

    page = await world.admin.page(world.session, SafetyReviewQuery(limit=1), CODEC)
    rest = await world.admin.page(world.session, SafetyReviewQuery(limit=1, cursor=page.next_cursor), CODEC)
    moderation_only = await world.admin.page(world.session, SafetyReviewQuery(check=CheckType.MODERATION), CODEC)
    injection_only = await world.admin.page(world.session, SafetyReviewQuery(check=CheckType.INJECTION), CODEC)

    assert [item.id for item in page.items] == [second]
    assert page.next_cursor is not None
    assert [item.id for item in rest.items] == [first]
    assert rest.next_cursor is None
    assert moderation_only.items == []
    assert len(injection_only.items) == 2
    assert injection_only.items[0].subject_type is SubjectType.MEMORY


async def test_a_detail_carries_scores_excerpt_and_the_users_history_and_is_audited() -> None:
    world = World()
    review_id = await world.held_memory()

    detail = await world.admin.detail(world.session, REVIEWER, review_id)

    assert detail.excerpt == f"Remember my style {AMBIGUOUS_MARKER}"
    assert detail.category_scores == {"malicious": 0.7}
    assert detail.user is not None
    assert detail.user.flagged_last_90_days == 1
    assert len(detail.user.history) == 2
    assert world.audit.events[0].action == "safety.review.read"


async def test_restricted_reviews_never_show_content_and_need_the_settings_permission() -> None:
    world = World()
    review_id = await world.matched_upload()

    detail = await world.admin.detail(world.session, REVIEWER, review_id)

    assert detail.is_restricted
    assert detail.excerpt is None
    assert detail.category_scores == {}
    assert detail.request_id is None
    assert detail.legal_hold_until is not None
    with pytest.raises(RestrictedReviewError):
        await world.admin.resolve(world.session, REVIEWER, review_id, approve=True, notes=None)
    resolved = await world.admin.resolve(world.session, SUPER, review_id, approve=False, notes="Confirmed")
    assert resolved.status == "rejected"
    assert resolved.legal_hold_until == detail.legal_hold_until


async def test_resolving_publishes_the_outcome_audits_and_is_idempotent() -> None:
    world = World()
    review_id = await world.held_memory()

    approved = await world.admin.resolve(world.session, REVIEWER, review_id, approve=True, notes="Looks fine")
    again = await world.admin.resolve(world.session, REVIEWER, review_id, approve=True, notes=None)

    assert approved.status == "approved"
    assert approved.reviewer_id == ADMIN
    assert approved.notes == "Looks fine"
    assert again.status == "approved"
    resolved = [event for event in world.safety.publisher.events if isinstance(event, SafetyReviewResolved)]
    assert len(resolved) == 1
    assert resolved[0].approved
    assert resolved[0].subject_type == "memory"
    assert world.audit.events[-1].action == "safety.review.approved"
    assert "Looks fine" not in str(world.audit.events[-1].metadata)
    with pytest.raises(SafetyReviewResolvedError):
        await world.admin.resolve(world.session, REVIEWER, review_id, approve=False, notes=None)
    excluded = await world.safety.service().excluded_subjects(SubjectType.MEMORY, [resolved[0].subject_id or new_id()])
    assert excluded == frozenset()


async def test_a_missing_review_is_not_found() -> None:
    world = World()

    with pytest.raises(SafetyReviewNotFoundError):
        await world.admin.detail(world.session, REVIEWER, new_id())


async def test_statistics_count_checks_categories_open_reviews_and_outages() -> None:
    world = World()
    await world.held_memory()
    await world.safety.service().check_text(
        TextSubject(SubjectType.QUERY, "Explain tides mo-fake-moderation:hate:900", USER)
    )
    await world.safety.service().check_text(
        TextSubject(SubjectType.QUERY, "Explain tides mo-fake-moderation:unavailable", USER)
    )

    statistics = await world.admin.statistics(world.session, 7)

    counts = {(row.check, row.decision.value): row.count for row in statistics.checks}
    assert counts[(CheckType.MODERATION, "block")] == 2
    assert counts[(CheckType.INJECTION, "review")] == 1
    assert [(row.category, row.count) for row in statistics.categories if row.category == "hate"] == [("hate", 1)]
    assert statistics.open_reviews == 1
    assert statistics.unavailable == 1
    assert statistics.until - statistics.since == timedelta(days=7)


async def test_settings_are_read_with_versions_locks_and_providers() -> None:
    world = World(production=True)
    world.settings.values_by_key["safety.injection_threshold_milli"] = StoredSetting(850, 3)

    view = await world.admin.settings_view(world.session)

    assert view.thresholds == DEFAULT_MODERATION_THRESHOLDS
    assert view.fail_closed.child_safety
    assert view.injection_threshold_milli == 850
    assert view.versions.injection_threshold_milli == 3
    assert view.versions.thresholds == 1
    assert view.locked_checks == [CheckType.CHILD_SAFETY, CheckType.MALWARE]
    assert view.providers.child_safety_configured


async def test_settings_updates_carry_versions_and_are_audited() -> None:
    world = World()
    relaxed = FailClosedView.of(DEFAULT_FAIL_CLOSED.model_copy(update={"likeness": False}))
    body = SafetySettingsUpdate(
        thresholds=ThresholdsUpdate(value=DEFAULT_MODERATION_THRESHOLDS, version=1),
        fail_closed=FailClosedUpdate(value=relaxed, version=1),
        injection_threshold_milli=InjectionThresholdUpdate(value=950, version=1),
    )

    view = await world.admin.update_settings(world.session, SUPER, body)

    assert [update[0] for update in world.settings.updates] == [
        "safety.thresholds",
        "safety.fail_closed",
        "safety.injection_threshold_milli",
    ]
    assert world.settings.updates[0][1] == thresholds_json(DEFAULT_MODERATION_THRESHOLDS)
    assert world.settings.updates[1][1] == fail_closed_json(relaxed.switches())
    assert view.injection_threshold_milli == 950
    assert not view.fail_closed.likeness
    assert view.versions.injection_threshold_milli == 2
    assert world.audit.events[-1].action == "safety.settings.updated"
    with pytest.raises(ConflictError):
        await world.admin.update_settings(
            world.session,
            SUPER,
            SafetySettingsUpdate(injection_threshold_milli=InjectionThresholdUpdate(value=900, version=1)),
        )


async def test_settings_need_an_actor() -> None:
    world = World()
    body = SafetySettingsUpdate(injection_threshold_milli=InjectionThresholdUpdate(value=950, version=1))

    with pytest.raises(ForbiddenError):
        await world.admin.update_settings(
            world.session, Reviewer(None, can_resolve_restricted=True, context=None), body
        )


def test_an_empty_settings_update_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one"):
        SafetySettingsUpdate()


def test_fail_closed_views_speak_camel_case() -> None:
    view = FailClosedView.of(DEFAULT_FAIL_CLOSED)

    assert view.model_dump()["childSafety"] is True
    assert FailClosedView.model_validate(
        {"moderation": True, "injection": True, "childSafety": False, "malware": True, "likeness": True}
    ).switches().relaxed() == {CheckType.CHILD_SAFETY}
