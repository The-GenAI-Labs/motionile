from uuid import UUID

import structlog

from motionile.modules.publishing.domain import PublicationStatus
from motionile.modules.publishing.publication_support import PublicationDeps
from motionile.modules.publishing.publish_flow import PublishFlow

logger = structlog.get_logger(__name__)


class DeletedUserCleanup:
    def __init__(self, deps: PublicationDeps, flow: PublishFlow) -> None:
        self._deps = deps
        self._flow = flow

    async def run(self, user_id: UUID) -> int:
        async with self._deps.transaction() as session:
            ids = [item.id for item in await self._deps.store_factory(session).open_publications(user_id)]
        stopped = 0
        for publication_id in ids:
            try:
                stopped += int(await self._stop(user_id, publication_id))
            except Exception:
                logger.exception("publishing.deleted_user_cleanup_failed", publication_id=str(publication_id))
        return stopped

    async def _stop(self, user_id: UUID, publication_id: UUID) -> bool:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            publication = await store.get_publication(user_id, publication_id, lock=True)
            if publication is None:
                return False
            status = PublicationStatus(publication.status)
            if status in {PublicationStatus.DRAFT, PublicationStatus.SCHEDULED}:
                await self._flow.cancel_locked(session, store, user_id, publication, None)
                return True
            if status is PublicationStatus.PUBLISHING:
                await self._flow.cancel_pending(session, store, user_id, publication)
                return True
            return False
