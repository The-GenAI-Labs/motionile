from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.integration.media_support import MediaApi
from tests.integration.memory.support import MemoryApi, purge_memories

from motionile.modules.memory.dependencies import get_memory_service
from motionile.modules.memory.factory import build_memory_service


@pytest.fixture
async def memory_api(media_api: MediaApi) -> AsyncIterator[MemoryApi]:
    await purge_memories(media_api)
    api = MemoryApi(media_api)

    def enqueue_embed(session: AsyncSession, user_id: UUID, memory_id: UUID) -> None:
        del session
        api.embeds.append((user_id, memory_id))

    def enqueue_feedback(session: AsyncSession, job_id: UUID) -> None:
        del session
        api.feedback.append(job_id)

    media_api.app.dependency_overrides[get_memory_service] = lambda: build_memory_service(
        media_api.resources, enqueue_embed, enqueue_feedback
    )
    yield api
    await purge_memories(media_api)
