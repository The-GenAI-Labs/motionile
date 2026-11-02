from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.settings import make_settings

from motionile.core.clock import FrozenClock
from motionile.core.config import SearchSettings
from motionile.core.http.safe_client import SafeHttpClient
from motionile.core.ids import new_id
from motionile.engine.ai.search import ExaProvider, FakeSearchProvider, TavilyProvider
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.generation.admin_schemas import AnalyticsQuery
from motionile.modules.generation.exceptions import PIN_MESSAGES, PinnedSkillsUnfitError
from motionile.modules.generation.insights_repository import CommentRow, ContextTotals, FeedbackTotals
from motionile.modules.generation.insights_service import InsightsService
from motionile.modules.generation.lookups import web_search_mode
from motionile.modules.generation.search_wiring import (
    FIXTURE_PAGE_URL,
    SearchKeyMissingError,
    build_search_provider,
    fixture_results,
)
from motionile.modules.skills import PinFailureCode

NOW = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)
EMPTY_CONTEXT = ContextTotals(0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)


class StubInsights:
    def __init__(
        self,
        context: ContextTotals = EMPTY_CONTEXT,
        feedback: FeedbackTotals | None = None,
        comments: list[CommentRow] | None = None,
    ) -> None:
        self.context = context
        self.feedback = feedback or FeedbackTotals({}, {}, [])
        self.comments = comments or []
        self.windows: list[tuple[datetime, datetime]] = []

    def factory(self, session: AsyncSession) -> "StubInsights":
        del session
        return self

    async def context_totals(self, start: datetime, end: datetime) -> ContextTotals:
        self.windows.append((start, end))
        return self.context

    async def feedback_totals(self, start: datetime, end: datetime) -> FeedbackTotals:
        self.windows.append((start, end))
        return self.feedback

    async def recent_comments(self, start: datetime, end: datetime, limit: int) -> list[CommentRow]:
        del start, end
        return self.comments[:limit]


class RecordedAudit:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def __call__(self, session: AsyncSession, event: AuditEvent, context: AuditContext | None) -> UUID:
        del session, context
        self.events.append(event)
        return new_id()


ADMIN_ID = new_id()


def service(stub: StubInsights, audit: RecordedAudit | None = None) -> InsightsService:
    return InsightsService(FrozenClock(NOW), stub.factory, audit or RecordedAudit())


async def test_context_usage_reports_counts_rates_and_search_cost() -> None:
    totals = ContextTotals(
        completed_jobs=20,
        jobs_with_memories=10,
        memories_used=34,
        jobs_with_library_sources=5,
        library_sources_used=8,
        jobs_with_web_search=4,
        web_pages_used=19,
        web_search_calls=4,
        web_search_cost_micros_usd=32_000,
        jobs_with_user_skills=2,
        pinned_skill_uses=3,
        preview_jobs=6,
    )
    stub = StubInsights(totals)

    view = await service(stub).context_usage(AsyncSession(), AnalyticsQuery())

    assert (view.completed_jobs, view.web_search_calls, view.web_search_cost_micros_usd) == (20, 4, 32_000)
    assert (view.memory_rate, view.library_source_rate, view.web_search_rate, view.user_skill_rate) == (
        0.5,
        0.25,
        0.2,
        0.1,
    )
    assert (view.preview_jobs, view.pinned_skill_uses, view.web_pages_used) == (6, 3, 19)
    assert view.date_to == date(2026, 10, 24)
    assert (view.date_to - view.date_from).days == 29
    lower, upper = stub.windows[0]
    assert upper - lower == timedelta(days=30)


async def test_rates_are_absent_when_no_job_finished() -> None:
    view = await service(StubInsights()).context_usage(AsyncSession(), AnalyticsQuery())

    assert (view.memory_rate, view.web_search_rate, view.library_source_rate, view.user_skill_rate) == (
        None,
        None,
        None,
        None,
    )


async def test_the_feedback_overview_fills_every_rating_and_averages() -> None:
    job_id = new_id()
    stub = StubInsights(
        feedback=FeedbackTotals(
            distribution={5: 3, 4: 1, 1: 1},
            tags={"clear": 3, "too_fast": 1},
            days=[(date(2026, 10, 23), 2, 4.5), (date(2026, 10, 24), 3, None)],
        ),
        comments=[CommentRow(job_id, 1, ["too_fast"], "Too quick for me", NOW)],
    )

    view = await service(stub).feedback_overview(AsyncSession(), ADMIN_ID, AnalyticsQuery())

    assert [(bucket.rating, bucket.count) for bucket in view.distribution] == [(1, 1), (2, 0), (3, 0), (4, 1), (5, 3)]
    assert (view.total, view.average_rating) == (5, 4.0)
    assert [(item.tag, item.count) for item in view.tags] == [("clear", 3), ("too_fast", 1)]
    assert [(item.day, item.count, item.average_rating) for item in view.days] == [
        (date(2026, 10, 23), 2, 4.5),
        (date(2026, 10, 24), 3, None),
    ]
    assert [(item.job_id, item.rating, item.comment) for item in view.recent_comments] == [
        (job_id, 1, "Too quick for me")
    ]


async def test_an_empty_feedback_overview_has_no_average() -> None:
    view = await service(StubInsights()).feedback_overview(AsyncSession(), ADMIN_ID, AnalyticsQuery())

    assert (view.total, view.average_rating, view.days, view.recent_comments) == (0, None, [], [])
    assert [bucket.count for bucket in view.distribution] == [0, 0, 0, 0, 0]


async def test_reading_the_feedback_comments_of_every_user_is_audited_without_the_comment_text() -> None:
    audit = RecordedAudit()
    stub = StubInsights(comments=[CommentRow(new_id(), 2, [], "A private remark", NOW)])

    await service(stub, audit).feedback_overview(AsyncSession(), ADMIN_ID, AnalyticsQuery())

    (event,) = audit.events
    assert (event.action, event.actor_type, event.actor_user_id) == ("feedback.admin_listed", ActorType.ADMIN, ADMIN_ID)
    assert event.target_type == "job_feedback"
    assert event.metadata == {"dateFrom": "2026-09-25", "dateTo": "2026-10-24", "comments": 1}
    assert "A private remark" not in repr(event)


async def test_the_context_analytics_hold_no_per_user_text_and_write_no_audit_entry() -> None:
    audit = RecordedAudit()

    await service(StubInsights(), audit).context_usage(AsyncSession(), AnalyticsQuery())

    assert audit.events == []


def client() -> SafeHttpClient:
    return SafeHttpClient(make_settings().outbound_http, allowed_hosts=("api.tavily.com",))


def test_fake_mode_serves_the_fixture_page_without_a_network() -> None:
    provider = build_search_provider(make_settings(), client())

    assert isinstance(provider, FakeSearchProvider)
    assert [result.url for result in fixture_results("anything")] == [FIXTURE_PAGE_URL]


def test_a_configured_provider_is_built_from_its_key() -> None:
    live = make_settings().model_copy(update={"app": make_settings().app.model_copy(update={"providers_mode": "live"})})
    tavily = live.model_copy(
        update={"search": SearchSettings(provider="tavily", tavily_api_key=SecretStr("tvly-key-value"))}
    )
    exa = live.model_copy(update={"search": SearchSettings(provider="exa", exa_api_key=SecretStr("exa-key-value"))})

    assert isinstance(build_search_provider(tavily, client()), TavilyProvider)
    assert isinstance(build_search_provider(exa, client()), ExaProvider)


def test_a_live_provider_without_a_key_is_refused() -> None:
    live = make_settings().model_copy(update={"app": make_settings().app.model_copy(update={"providers_mode": "live"})})
    keyless = live.model_copy(update={"search": SearchSettings(provider="tavily")})

    with pytest.raises(SearchKeyMissingError):
        build_search_provider(keyless, client())


def test_the_tavily_and_exa_providers_never_expose_their_key() -> None:
    provider = TavilyProvider(client(), SecretStr("tvly-secret-value"))

    assert "tvly-secret-value" not in repr(provider)


def test_every_pin_failure_code_has_a_fixed_message_that_names_no_skill() -> None:
    for code in PinFailureCode:
        error = PinnedSkillsUnfitError(code.value, new_id())
        assert error.detail == PIN_MESSAGES[code.value]
        assert error.extensions["reason"] == code.value


def test_an_unknown_reason_gets_the_generic_message() -> None:
    error = PinnedSkillsUnfitError("something_else")

    assert error.detail == "The pinned skills cannot be used for this video."
    assert "skillId" not in error.extensions


@pytest.mark.parametrize(("stored", "expected"), [("on", "on"), ("off", "off"), ("auto", "auto"), ("weird", "auto")])
def test_stored_web_search_modes_map_to_the_job_modes(stored: str, expected: str) -> None:
    assert web_search_mode(stored) == expected
