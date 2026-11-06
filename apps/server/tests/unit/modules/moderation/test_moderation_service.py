from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.trust import (
    AuditTrail,
    FakeCreators,
    FakeLimiter,
    FakeOwners,
    FakeSettings,
    FakeShares,
    ReportWorld,
    SentNotices,
)

from motionile.core.clock import FrozenClock
from motionile.core.errors import ValidationAppError
from motionile.core.ids import new_id
from motionile.modules.audit import AuditContext
from motionile.modules.generation import FastCreator
from motionile.modules.moderation import ContentReport
from motionile.modules.moderation.exceptions import (
    ReportActionNotApplicableError,
    ReportAlreadyHandledError,
    ReportNotFoundError,
)
from motionile.modules.moderation.schemas import (
    ApplyLimitsRequest,
    ReportActionRequest,
    ReportCreateRequest,
)
from motionile.modules.moderation.service import (
    ModerationDeps,
    ModerationQueue,
    Moderator,
    Reporter,
    ReportIntake,
    VelocityDetector,
)

NOW = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
SLUG = "abcdefghij12"
OWNER = new_id()
REPORTER = Reporter(user_id=None, ip="203.0.113.7")
MODERATOR = Moderator(user_id=new_id(), context=AuditContext())


@dataclass
class ScriptedTextScreen:
    hold: bool = False
    error: Exception | None = None
    seen: list[tuple[UUID | None, str]] = field(default_factory=list[tuple[UUID | None, str]])

    async def screen(self, user_id: UUID | None, text: str) -> bool:
        self.seen.append((user_id, text))
        if self.error is not None:
            raise self.error
        return self.hold


@dataclass
class Harness:
    clock: FrozenClock
    world: ReportWorld
    shares: FakeShares
    owners: FakeOwners
    limiter: FakeLimiter
    settings: FakeSettings
    notices: SentNotices
    audit: AuditTrail
    intake: ReportIntake
    queue: ModerationQueue
    deps: ModerationDeps


def build() -> Harness:
    clock = FrozenClock(NOW)
    world = ReportWorld(clock)
    shares = FakeShares()
    owners = FakeOwners()
    owners.add(OWNER)
    limiter = FakeLimiter(clock)
    settings = FakeSettings()
    notices = SentNotices()
    audit = AuditTrail()
    deps = ModerationDeps(
        reports=world.store,
        shares=shares,
        owners=owners,
        limiter=limiter,
        settings=settings,
        notify=notices.send,
        audit=audit.record,
        clock=clock,
        screen=ScriptedTextScreen(),
    )
    shares.publish(SLUG, OWNER)
    return Harness(
        clock, world, shares, owners, limiter, settings, notices, audit, ReportIntake(deps), ModerationQueue(deps), deps
    )


def report_request(reason: str = "violence") -> ReportCreateRequest:
    return ReportCreateRequest.model_validate({"shareSlug": SLUG, "reason": reason, "details": "  graphic  "})


async def reported(harness: Harness, reason: str = "violence") -> ContentReport:
    await harness.intake.report(AsyncSession(), report_request(reason), REPORTER)
    return next(iter(harness.world.reports.values()))


async def test_a_report_on_a_live_share_link_is_stored_with_its_subject() -> None:
    harness = build()

    receipt = await harness.intake.report(AsyncSession(), report_request(), REPORTER)

    assert receipt.status == "received"
    (report,) = harness.world.reports.values()
    target = harness.shares.targets[SLUG]
    assert report.share_link_id == target.link_id
    assert report.job_id == target.job_id
    assert report.subject_user_id == OWNER
    assert report.details == "graphic"
    assert report.reporter_ip == "203.0.113.7"


async def test_an_unknown_slug_returns_the_same_receipt_and_stores_nothing() -> None:
    harness = build()
    request = ReportCreateRequest.model_validate({"shareSlug": "zzzzzzzzzz99", "reason": "spam_or_scam"})

    receipt = await harness.intake.report(AsyncSession(), request, REPORTER)

    assert receipt.status == "received"
    assert harness.world.reports == {}


async def test_a_repeated_report_from_the_same_address_is_not_stored_twice() -> None:
    harness = build()
    await harness.intake.report(AsyncSession(), report_request(), REPORTER)

    await harness.intake.report(AsyncSession(), report_request("privacy"), REPORTER)

    assert len(harness.world.reports) == 1


def test_signed_out_reporters_cannot_choose_the_system_reason() -> None:
    with pytest.raises(ValueError, match="reason"):
        ReportCreateRequest.model_validate({"shareSlug": SLUG, "reason": "job_velocity"})


async def test_disabling_the_share_link_blocks_it_closes_the_report_and_tells_the_owner() -> None:
    harness = build()
    report = await reported(harness)
    report_id = report.id

    detail = await harness.queue.disable_share_link(
        AsyncSession(), MODERATOR, report_id, ReportActionRequest(resolution="Graphic violence")
    )

    assert detail.status == "actioned"
    assert detail.action == "share_link_disabled"
    assert detail.handled_by == MODERATOR.user_id
    assert harness.shares.blocked[harness.shares.targets[SLUG].link_id] == "Graphic violence"
    assert harness.notices.templates() == ["content_disabled"]
    assert harness.notices.notices[0][2] == {"Reason": "Violence or graphic content"}
    assert "moderation.share_link_disabled" in harness.audit.actions()


async def test_repeating_an_action_is_idempotent_and_a_different_action_conflicts() -> None:
    harness = build()
    report = await reported(harness)
    report_id = report.id
    await harness.queue.disable_share_link(AsyncSession(), MODERATOR, report_id, ReportActionRequest())

    again = await harness.queue.disable_share_link(AsyncSession(), MODERATOR, report_id, ReportActionRequest())

    assert again.action == "share_link_disabled"
    assert harness.notices.templates() == ["content_disabled"]
    with pytest.raises(ReportAlreadyHandledError):
        await harness.queue.dismiss(AsyncSession(), MODERATOR, report_id, ReportActionRequest())


async def test_suspending_the_owner_goes_through_the_users_path_and_notifies_once() -> None:
    harness = build()
    report = await reported(harness, "hate_or_harassment")

    detail = await harness.queue.suspend_owner(AsyncSession(), MODERATOR, report.id, ReportActionRequest())

    assert detail.action == "owner_suspended"
    assert harness.owners.suspended == [(OWNER, "report:hate_or_harassment")]
    assert harness.notices.templates() == ["account_suspended"]
    assert detail.owner is not None
    assert detail.owner.status == "suspended"


async def test_applying_limits_uses_the_requested_hours_and_lifting_removes_them() -> None:
    harness = build()
    report = await reported(harness, "spam_or_scam")

    detail = await harness.queue.apply_limits(AsyncSession(), MODERATOR, report.id, ApplyLimitsRequest(hours=6))

    assert detail.action == "limits_applied"
    assert detail.owner is not None
    assert detail.owner.limited_until == NOW + timedelta(hours=6)
    assert harness.notices.templates() == ["account_limited"]
    lifted = await harness.queue.lift_limits(AsyncSession(), MODERATOR, OWNER)
    assert lifted.limited_until is None
    assert await harness.limiter.active(OWNER) is None
    assert "moderation.limits_lifted" in harness.audit.actions()


async def test_applying_limits_defaults_to_the_setting() -> None:
    harness = build()
    harness.settings.integers["abuse.auto_limit_hours"] = 48
    report = await reported(harness)

    await harness.queue.apply_limits(AsyncSession(), MODERATOR, report.id, ApplyLimitsRequest())

    limit = await harness.limiter.active(OWNER)
    assert limit is not None
    assert limit.until == NOW + timedelta(hours=48)


async def test_dismissing_sends_no_notice() -> None:
    harness = build()
    report = await reported(harness)

    detail = await harness.queue.dismiss(AsyncSession(), MODERATOR, report.id, ReportActionRequest(resolution="ok"))

    assert detail.status == "dismissed"
    assert detail.action is None
    assert detail.resolution == "ok"
    assert harness.notices.notices == []


async def test_the_detail_shows_the_subject_and_the_owner_history() -> None:
    harness = build()
    report = await reported(harness)
    other = Reporter(user_id=new_id(), ip="198.51.100.2")
    await harness.intake.report(AsyncSession(), report_request("privacy"), other)

    detail = await harness.queue.detail(AsyncSession(), MODERATOR, report.id)

    assert detail.share is not None
    assert detail.share.slug == SLUG
    assert detail.share.job_title == "Redis caching"
    assert detail.owner is not None
    assert detail.owner.prior_reports == 1
    assert "moderation.report.read" in harness.audit.actions()


async def test_account_reports_cannot_disable_a_share_link() -> None:
    harness = build()
    store = harness.world.store(AsyncSession())
    report = await store.insert_velocity_report(OWNER, "35 videos")

    with pytest.raises(ReportActionNotApplicableError):
        await harness.queue.disable_share_link(AsyncSession(), MODERATOR, report.id, ReportActionRequest())


async def test_an_unknown_report_is_not_found() -> None:
    harness = build()

    with pytest.raises(ReportNotFoundError):
        await harness.queue.detail(AsyncSession(), MODERATOR, new_id())


async def test_lifting_a_share_block_is_audited() -> None:
    harness = build()
    link_id = harness.shares.targets[SLUG].link_id
    harness.shares.blocked[link_id] = "Copyright"

    view = await harness.queue.unblock_share_link(AsyncSession(), MODERATOR, link_id)

    assert view.blocked is False
    assert link_id not in harness.shares.blocked
    assert "moderation.share_link_unblocked" in harness.audit.actions()


async def test_the_velocity_detector_flags_once_a_day_and_applies_the_automatic_limit() -> None:
    harness = build()
    creators = FakeCreators([FastCreator(OWNER, 31), FastCreator(new_id(), 5)])
    detector = VelocityDetector(harness.deps, creators)

    first = await detector.run(AsyncSession())
    harness.clock.advance(timedelta(minutes=10))
    second = await detector.run(AsyncSession())

    assert (first.flagged, first.limited) == (1, 1)
    assert (second.flagged, second.limited) == (0, 0)
    (report,) = harness.world.reports.values()
    assert (report.subject_type, report.source, report.reason) == ("account", "system", "job_velocity")
    limit = await harness.limiter.active(OWNER)
    assert limit is not None
    assert limit.until == NOW + timedelta(hours=24)
    assert limit.source == "velocity_detector"
    assert harness.notices.templates() == ["account_limited"]
    harness.clock.advance(timedelta(days=1))
    third = await detector.run(AsyncSession())
    assert third.flagged == 1


async def test_the_velocity_detector_only_flags_when_automatic_limits_are_off() -> None:
    harness = build()
    harness.settings.booleans["abuse.auto_limit_enabled"] = False
    detector = VelocityDetector(harness.deps, FakeCreators([FastCreator(OWNER, 90)]))

    result = await detector.run(AsyncSession())

    assert (result.flagged, result.limited) == (1, 0)
    assert await harness.limiter.active(OWNER) is None
    assert harness.notices.notices == []


async def test_report_details_are_screened_and_a_refusal_stores_nothing() -> None:
    harness = build()
    screen = ScriptedTextScreen(error=ValidationAppError(code="content_blocked"))
    intake = ReportIntake(replace(harness.deps, screen=screen))

    with pytest.raises(ValidationAppError):
        await intake.report(AsyncSession(), report_request(), REPORTER)

    assert screen.seen == [(REPORTER.user_id, "graphic")]
    assert harness.world.reports == {}


async def test_held_report_details_are_still_stored_for_moderators() -> None:
    harness = build()
    intake = ReportIntake(replace(harness.deps, screen=ScriptedTextScreen(hold=True)))

    await intake.report(AsyncSession(), report_request(), REPORTER)

    assert len(harness.world.reports) == 1
