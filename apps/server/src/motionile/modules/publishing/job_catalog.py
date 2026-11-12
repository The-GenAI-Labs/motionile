from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.job_options import JobStatus
from motionile.engine.provenance import AiDisclosure
from motionile.modules.generation import GenerationService, Job, JobNotFoundError
from motionile.modules.media import Aspect
from motionile.modules.publishing.exceptions import JobNotPublishableError, PublicationJobNotFoundError
from motionile.modules.publishing.ports import PublishableJob

MILLISECONDS_PER_SECOND = 1_000


@dataclass(frozen=True, slots=True)
class JobLabels:
    ai_disclosure: AiDisclosure
    brand_profile_id: UUID | None


class JobLabelReader(Protocol):
    async def labels(self, user_id: UUID, job_id: UUID) -> JobLabels: ...


class SqlJobLabels:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def labels(self, user_id: UUID, job_id: UUID) -> JobLabels:
        statement = select(Job.ai_disclosure, Job.brand_profile_id).where(Job.id == job_id, Job.user_id == user_id)
        row = (await self._session.execute(statement)).one_or_none()
        if row is None:
            raise PublicationJobNotFoundError
        disclosure = AiDisclosure(row.ai_disclosure) if row.ai_disclosure is not None else AiDisclosure.AI_ASSISTED
        return JobLabels(disclosure, row.brand_profile_id)


class GenerationJobCatalog:
    def __init__(
        self, service: GenerationService, labels: Callable[[AsyncSession], JobLabelReader] = SqlJobLabels
    ) -> None:
        self._service = service
        self._labels = labels

    async def publishable(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> PublishableJob:
        try:
            job = await self._service.get(session, user_id, job_id)
        except JobNotFoundError:
            raise PublicationJobNotFoundError from None
        if job.status is not JobStatus.COMPLETED or job.render_id is None or job.options.preview:
            raise JobNotPublishableError
        labels = await self._labels(session).labels(user_id, job_id)
        return PublishableJob(
            id=job.id,
            render_id=job.render_id,
            title=job.query,
            duration_ms=job.options.duration_seconds * MILLISECONDS_PER_SECOND,
            aspects=tuple(Aspect(aspect) for aspect in job.options.aspects),
            ai_disclosure=labels.ai_disclosure,
            brand_profile_id=labels.brand_profile_id,
        )
