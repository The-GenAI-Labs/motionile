from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.generation import ShareService


class GenerationShareLinks:
    def __init__(self, service: ShareService) -> None:
        self._service = service

    async def ensure(self, session: AsyncSession, user_id: UUID, job_id: UUID, *, allow_indexing: bool) -> str:
        link = await self._service.ensure_link(session, user_id, job_id, allow_indexing=allow_indexing)
        return link.url
