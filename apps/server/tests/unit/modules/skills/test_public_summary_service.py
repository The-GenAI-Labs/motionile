from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

import pytest
from tests.fakes.trust import AuditTrail, fake_transaction

from motionile.core.clock import FrozenClock
from motionile.core.ids import new_id
from motionile.engine.ai.llm.models import CallContext
from motionile.engine.ai.skills.summary import SummaryRejectedError, SummarySource
from motionile.modules.audit import AuditContext
from motionile.modules.skills.summary_repository import SummaryCandidate, SummaryRecord
from motionile.modules.skills.summary_service import (
    PublicSummaryInvalidError,
    PublicSummaryNotFoundError,
    PublicSummaryService,
    PublicSummaryUpdateRequest,
)

NOW = datetime(2026, 11, 4, 10, 0, tzinfo=UTC)
ADMIN = new_id()
SKILL = new_id()


@dataclass
class Store:
    versions: dict[UUID, SummaryRecord] = field(default_factory=dict[UUID, SummaryRecord])
    bodies: dict[UUID, str] = field(default_factory=dict[UUID, str])

    def add(self, slug: str, body: str) -> UUID:
        version_id = new_id()
        self.versions[version_id] = SummaryRecord(SKILL, slug, version_id, 1, None, None, None)
        self.bodies[version_id] = body
        return version_id

    async def missing(self, limit: int) -> list[SummaryCandidate]:
        return [
            SummaryCandidate(
                record.version_id, record.slug, record.slug.title(), "desc", self.bodies[record.version_id]
            )
            for record in self.versions.values()
            if record.summary_md is None
        ][:limit]

    async def store_generated(self, version_id: UUID, summary_md: str) -> bool:
        record = self.versions[version_id]
        if record.summary_md is not None:
            return False
        self.versions[version_id] = SummaryRecord(
            record.skill_id, record.slug, version_id, record.version, summary_md, None, None
        )
        return True

    async def record(self, slug: str, version_id: UUID) -> SummaryRecord | None:
        record = self.versions.get(version_id)
        return record if record is not None and record.slug == slug else None

    async def review(self, version_id: UUID, summary_md: str, reviewer: UUID, at: datetime) -> None:
        record = self.versions[version_id]
        self.versions[version_id] = SummaryRecord(
            record.skill_id, record.slug, version_id, record.version, summary_md, at, reviewer
        )


@dataclass
class Summarizer:
    rejected: set[str] = field(default_factory=set[str])
    contexts: list[CallContext] = field(default_factory=list[CallContext])

    async def summarize(self, source: SummarySource, context: CallContext) -> str:
        self.contexts.append(context)
        if source.slug in self.rejected:
            raise SummaryRejectedError(source.slug)
        return f"A skill for {source.name.lower()} videos with calm pacing."


def build() -> tuple[PublicSummaryService, Store, AuditTrail]:
    store = Store()
    audit = AuditTrail()
    service = PublicSummaryService(fake_transaction, lambda _session: store, FrozenClock(NOW), audit.record)
    return service, store, audit


async def test_missing_summaries_are_generated_once_and_rejections_are_counted() -> None:
    service, store, audit = build()
    good = store.add("whiteboard", "body one")
    store.add("terminal", "body two")
    summarizer = Summarizer(rejected={"terminal"})

    report = await service.generate_missing(summarizer, ADMIN)
    again = await service.generate_missing(Summarizer(rejected={"terminal"}), ADMIN)

    assert (report.generated, report.rejected, report.failed) == (1, 1, 0)
    assert (again.generated, again.rejected) == (0, 1)
    assert store.versions[good].summary_md == "A skill for whiteboard videos with calm pacing."
    assert store.versions[good].reviewed_at is None
    assert all(context.user_id == ADMIN for context in summarizer.contexts)
    assert audit.actions() == ["skills.public_summary.generated"]


async def test_an_admin_review_sets_the_text_reviewer_and_time() -> None:
    service, store, audit = build()
    version_id = store.add("whiteboard", "body")

    request = PublicSummaryUpdateRequest(summary_md="A hand-drawn look.")

    view = await service.review("whiteboard", version_id, request, ADMIN, AuditContext())

    assert (view.summary_md, view.reviewed, view.reviewed_by, view.reviewed_at) == (
        "A hand-drawn look.",
        True,
        ADMIN,
        NOW,
    )
    assert audit.actions() == ["skills.public_summary.reviewed"]


async def test_reviews_refuse_markup_and_unknown_versions() -> None:
    service, store, _ = build()
    version_id = store.add("whiteboard", "body")

    with pytest.raises(PublicSummaryInvalidError):
        await service.review(
            "whiteboard", version_id, PublicSummaryUpdateRequest(summary_md="<script>x</script>"), ADMIN, AuditContext()
        )
    with pytest.raises(PublicSummaryNotFoundError):
        await service.get("terminal", version_id)
