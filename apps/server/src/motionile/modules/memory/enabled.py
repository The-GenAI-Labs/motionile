from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.memory.repository import SqlMemoryRepository


async def memories_enabled(session: AsyncSession, user_id: UUID) -> bool:
    return await SqlMemoryRepository(session).memory_enabled(user_id)
