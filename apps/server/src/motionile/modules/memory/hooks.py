from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.memory.models import Memory
from motionile.modules.memory.repository import SqlMemoryRepository
from motionile.modules.users import export_registry, purge_registry

HOOK_NAME = "memories"


def memory_record(memory: Memory) -> dict[str, Any]:
    return {
        "id": str(memory.id),
        "kind": memory.kind,
        "content": memory.content,
        "status": memory.status,
        "source": memory.source,
        "source_ref": memory.source_ref,
        "last_used_at": memory.last_used_at.isoformat() if memory.last_used_at is not None else None,
        "created_at": memory.created_at.isoformat(),
        "updated_at": memory.updated_at.isoformat(),
    }


async def export_user_memories(session: AsyncSession, user_id: UUID) -> object:
    return [memory_record(memory) for memory in await SqlMemoryRepository(session).all_of(user_id)]


async def purge_user_memories(resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    del resources
    await SqlMemoryRepository(session).delete_many(user_id, None)


def register_hooks() -> None:
    purge_registry.register(HOOK_NAME, purge_user_memories)
    export_registry.register(HOOK_NAME, export_user_memories)
