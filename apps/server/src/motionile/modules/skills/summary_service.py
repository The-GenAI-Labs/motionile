from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Final, Protocol
from uuid import UUID

import structlog
from pydantic import Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.errors import NotFoundError, ValidationAppError
from motionile.core.schemas import ResponseModel, StrictModel
from motionile.engine.ai.llm.models import CallContext, LlmError
from motionile.engine.ai.skills.summary import MAX_SUMMARY_CHARS, SummaryRejectedError, SummarySource
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.skills.summary_repository import SummaryCandidate, SummaryRecord

GENERATE_BATCH: Final = 100
SUMMARY_CALL_KEY: Final = "skills.summary"
FORBIDDEN_MARKUP: Final = ("```", "<")

logger = structlog.get_logger(__name__)


class SummaryStore(Protocol):
    async def missing(self, limit: int) -> list[SummaryCandidate]: ...

    async def store_generated(self, version_id: UUID, summary_md: str) -> bool: ...

    async def record(self, slug: str, version_id: UUID) -> SummaryRecord | None: ...

    async def review(self, version_id: UUID, summary_md: str, reviewer: UUID, at: datetime) -> None: ...


class Summarizer(Protocol):
    async def summarize(self, source: SummarySource, context: CallContext) -> str: ...


type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type SummaryStoreFactory = Callable[[AsyncSession], SummaryStore]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[object]]


class PublicSummaryNotFoundError(NotFoundError):
    default_code = "skill_version_not_found"
    title = "Skill version not found"


class PublicSummaryInvalidError(ValidationAppError):
    default_code = "public_summary_invalid"
    title = "The public summary contains code or markup"


class PublicSummaryView(ResponseModel):
    skill_id: UUID
    slug: str
    version_id: UUID
    version: int
    summary_md: str | None
    reviewed: bool
    reviewed_at: datetime | None
    reviewed_by: UUID | None


class PublicSummaryUpdateRequest(StrictModel):
    summary_md: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_SUMMARY_CHARS * 2)
    ] = Field(description="Markdown shown to users and external assistants; no code, HTML or examples")


@dataclass(frozen=True, slots=True)
class SummaryReport:
    generated: int
    rejected: int
    failed: int


def summary_view(record: SummaryRecord) -> PublicSummaryView:
    return PublicSummaryView(
        skill_id=record.skill_id,
        slug=record.slug,
        version_id=record.version_id,
        version=record.version,
        summary_md=record.summary_md,
        reviewed=record.reviewed_at is not None,
        reviewed_at=record.reviewed_at,
        reviewed_by=record.reviewed_by,
    )


class PublicSummaryService:
    def __init__(
        self, transaction: Transaction, store_factory: SummaryStoreFactory, clock: Clock, audit: AuditRecorder
    ) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._clock = clock
        self._audit = audit

    async def generate_missing(self, summarizer: Summarizer, actor_user_id: UUID) -> SummaryReport:
        async with self._transaction() as session:
            candidates = await self._store_factory(session).missing(GENERATE_BATCH)
        generated = rejected = failed = 0
        for candidate in candidates:
            source = SummarySource(candidate.slug, candidate.name, candidate.description, candidate.body_md)
            context = CallContext(
                user_id=actor_user_id,
                job_id=None,
                stage="skill_summary",
                call_key=f"{SUMMARY_CALL_KEY}:{candidate.version_id}",
            )
            try:
                summary = await summarizer.summarize(source, context)
            except SummaryRejectedError:
                rejected += 1
                continue
            except LlmError as error:
                logger.warning("skills.summary_failed", slug=candidate.slug, code=error.code.value)
                failed += 1
                continue
            async with self._transaction() as session:
                if await self._store_factory(session).store_generated(candidate.version_id, summary):
                    generated += 1
                    await self._record(session, actor_user_id, "skills.public_summary.generated", candidate.version_id)
        logger.info("skills.summaries_generated", generated=generated, rejected=rejected, failed=failed)
        return SummaryReport(generated, rejected, failed)

    async def get(self, slug: str, version_id: UUID) -> PublicSummaryView:
        async with self._transaction() as session:
            record = await self._store_factory(session).record(slug, version_id)
        if record is None:
            raise PublicSummaryNotFoundError
        return summary_view(record)

    async def review(
        self,
        slug: str,
        version_id: UUID,
        request: PublicSummaryUpdateRequest,
        reviewer: UUID,
        context: AuditContext,
    ) -> PublicSummaryView:
        if any(marker in request.summary_md for marker in FORBIDDEN_MARKUP):
            raise PublicSummaryInvalidError
        async with self._transaction() as session:
            store = self._store_factory(session)
            record = await store.record(slug, version_id)
            if record is None:
                raise PublicSummaryNotFoundError
            await store.review(version_id, request.summary_md, reviewer, self._clock.now())
            await self._record(session, reviewer, "skills.public_summary.reviewed", version_id, context)
            updated = await store.record(slug, version_id)
        if updated is None:
            raise PublicSummaryNotFoundError
        return summary_view(updated)

    async def _record(
        self, session: AsyncSession, actor: UUID, action: str, version_id: UUID, context: AuditContext | None = None
    ) -> None:
        await self._audit(
            session,
            AuditEvent(
                action=action,
                actor_type=ActorType.ADMIN,
                actor_user_id=actor,
                target_type="skill_version",
                target_id=str(version_id),
            ),
            context,
        )
