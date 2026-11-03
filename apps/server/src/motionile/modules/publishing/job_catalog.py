from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.job_options import JobStatus
from motionile.modules.generation import GenerationService, JobNotFoundError
from motionile.modules.media import Aspect
from motionile.modules.publishing.exceptions import JobNotPublishableError, PublicationJobNotFoundError
from motionile.modules.publishing.ports import PublishableJob

MILLISECONDS_PER_SECOND = 1_000


class GenerationJobCatalog:
    def __init__(self, service: GenerationService) -> None:
        self._service = service

    async def publishable(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> PublishableJob:
        try:
            job = await self._service.get(session, user_id, job_id)
        except JobNotFoundError:
            raise PublicationJobNotFoundError from None
        if job.status is not JobStatus.COMPLETED or job.render_id is None or job.options.preview:
            raise JobNotPublishableError
        return PublishableJob(
            id=job.id,
            render_id=job.render_id,
            title=job.query,
            duration_ms=job.options.duration_seconds * MILLISECONDS_PER_SECOND,
            aspects=tuple(Aspect(aspect) for aspect in job.options.aspects),
        )
