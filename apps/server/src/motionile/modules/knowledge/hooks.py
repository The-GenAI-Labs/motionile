from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.knowledge.models import RagSource
from motionile.modules.knowledge.repository import SqlKnowledgeRepository
from motionile.modules.media import assets_for, user_knowledge_prefix
from motionile.modules.users import export_registry, purge_registry

HOOK_NAME = "knowledge"
TEXT_SEPARATOR = "\n\n"


def source_record(source: RagSource, text: str) -> dict[str, Any]:
    return {
        "id": str(source.id),
        "kind": source.kind,
        "title": source.title,
        "uri": source.uri,
        "status": source.status,
        "error_code": source.error_code,
        "content_type": source.content_type,
        "byte_size": source.byte_size,
        "chunk_count": source.chunk_count,
        "token_count": source.token_count,
        "fetched_at": source.fetched_at.isoformat() if source.fetched_at is not None else None,
        "created_at": source.created_at.isoformat(),
        "updated_at": source.updated_at.isoformat(),
        "text": text,
    }


async def export_user_knowledge(session: AsyncSession, user_id: UUID) -> object:
    store = SqlKnowledgeRepository(session)
    records: list[dict[str, Any]] = []
    for source in await store.sources_of(user_id):
        text = TEXT_SEPARATOR.join(await store.chunk_texts(user_id, source.id))
        records.append(source_record(source, text))
    return {"sources": records}


async def purge_user_knowledge(resources: Resources, session: AsyncSession, user_id: UUID) -> None:
    await SqlKnowledgeRepository(session).delete_all_of(user_id)
    prefix = user_knowledge_prefix(user_id)
    await assets_for(resources).delete_by_prefix(session, user_id, prefix)
    await resources.storage.delete_prefix(prefix)


def register_hooks() -> None:
    purge_registry.register(HOOK_NAME, purge_user_knowledge)
    export_registry.register(HOOK_NAME, export_user_knowledge)
