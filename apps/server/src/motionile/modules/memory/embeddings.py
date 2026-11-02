import hashlib
from uuid import UUID

import structlog

from motionile.engine.ai.llm.models import CallContext, Embedder
from motionile.modules.memory.repository import StoreFactory, Transaction

logger = structlog.get_logger(__name__)

EMBED_STAGE = "memory_embed"
DIGEST_CHARS = 16


def embed_call_key(memory_id: UUID, content: str) -> str:
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:DIGEST_CHARS]
    return f"memory-embed:{memory_id}:{digest}"


class MemoryEmbeddings:
    def __init__(self, transaction: Transaction, store_factory: StoreFactory, embedder: Embedder) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._embedder = embedder

    async def embed_memory(self, user_id: UUID, memory_id: UUID) -> bool:
        async with self._transaction() as session:
            memory = await self._store_factory(session).get(user_id, memory_id)
        if memory is None:
            return False
        if memory.embedding is not None and memory.model == self._embedder.model:
            return False
        content = memory.content
        context = CallContext(user_id, None, EMBED_STAGE, embed_call_key(memory_id, content))
        (vector,) = await self._embedder.embed([content], context)
        async with self._transaction() as session:
            stored = await self._store_factory(session).set_embedding(
                user_id, memory_id, content, vector, self._embedder.model
            )
        if not stored:
            logger.info("memory.embedding_stale", memory_id=str(memory_id))
        return stored
