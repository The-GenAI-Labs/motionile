from collections.abc import Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import SystemClock
from motionile.core.config import get_settings
from motionile.modules.credits import CreditsService
from motionile.modules.generation import job_deletion_hooks
from motionile.modules.publishing.domain import PublicationStatus
from motionile.modules.publishing.exceptions import JobHasActivePublicationError
from motionile.modules.publishing.publication_repository import PublicationStore, SqlPublicationRepository
from motionile.modules.publishing.target_credits import TargetCredits

HOOK_NAME = "publishing"
ACTIVE_STATUSES = frozenset({PublicationStatus.SCHEDULED.value, PublicationStatus.PUBLISHING.value})

type StoreFactory = Callable[[AsyncSession], PublicationStore]
type CreditsFactory = Callable[[], TargetCredits]


def default_credits() -> TargetCredits:
    clock = SystemClock()
    return TargetCredits(CreditsService(clock, get_settings().billing), clock)


class PublishingJobDeletion:
    def __init__(self, store_factory: StoreFactory, ledger: CreditsFactory) -> None:
        self._store_factory = store_factory
        self._ledger = ledger

    async def check(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> None:
        store = self._store_factory(session)
        if any(item.status in ACTIVE_STATUSES for item in await store.publications_of_job(user_id, job_id)):
            raise JobHasActivePublicationError

    async def cleanup(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> None:
        store = self._store_factory(session)
        wallet = self._ledger()
        for publication in await store.publications_of_job(user_id, job_id):
            for target in await store.targets_of(user_id, publication.id):
                await wallet.release(session, user_id, target)
            await store.delete_publication(user_id, publication.id)


def register_job_hooks() -> None:
    job_deletion_hooks.register(HOOK_NAME, PublishingJobDeletion(SqlPublicationRepository, default_credits))
