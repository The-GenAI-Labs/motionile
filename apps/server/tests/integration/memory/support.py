import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from tests.integration.media_support import MediaApi
from tests.integration.test_auth import csrf
from tests.unit.engine.ai.support import StaticPrompts

from motionile.core.db import Database
from motionile.engine.ai.llm.embeddings import hashed_vector
from motionile.modules.memory.ai_wiring import PROMPTS_KEY, embedder_for, extractor_for
from motionile.modules.memory.models import Memory
from motionile.modules.memory.proposals import MemoryProposer
from motionile.modules.memory.repository import NewMemory, SqlMemoryRepository
from motionile.modules.memory.runtime import PlatformRuntimeSettings
from motionile.modules.memory.screening import SafetyMemoryScreen
from motionile.modules.memory.sources import JobUserTexts, UserTextSources

BASE = "/v1/memory"
PREFERENCES = "/v1/users/me/preferences"


@dataclass
class MemoryApi:
    media: MediaApi
    embeds: list[tuple[UUID, UUID]] = field(default_factory=list[tuple[UUID, UUID]])
    feedback: list[UUID] = field(default_factory=list[UUID])

    @property
    def database(self) -> Database:
        return self.media.database

    @property
    def dimensions(self) -> int:
        return self.media.resources.settings.ai.embedding_dimensions

    @property
    def model(self) -> str:
        return embedder_for(self.media.resources).model

    def vector(self, text_value: str) -> list[float]:
        return hashed_vector(text_value, self.dimensions)

    async def create(self, client: AsyncClient, content: str, kind: str = "preference") -> Response:
        return await client.post(BASE, json={"kind": kind, "content": content}, headers=csrf(client))

    async def seed(  # noqa: PLR0913
        self,
        user_id: UUID,
        content: str,
        *,
        status: str = "active",
        source: str = "user",
        source_ref: str | None = None,
        embedded: bool = True,
        vector: Sequence[float] | None = None,
    ) -> Memory:
        embedding = (list(vector) if vector is not None else self.vector(content)) if embedded else None
        async with self.database.transaction() as session:
            return await SqlMemoryRepository(session).insert(
                NewMemory(
                    user_id=user_id,
                    kind="preference",
                    content=content,
                    status=status,
                    source=source,
                    source_ref=source_ref,
                    embedding=embedding,
                    model=self.model if embedding is not None else None,
                )
            )

    async def set_setting(self, key: str, value: object) -> None:
        resources = self.media.resources
        async with self.database.transaction() as session:
            await session.execute(
                text(
                    "INSERT INTO system_settings (key, value, version) VALUES (:key, CAST(:value AS jsonb), 1) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
                ),
                {"key": key, "value": json.dumps(value)},
            )
        await resources.redis_store.delete(resources.redis_store.keys.key("platform.setting", key))

    async def scalar(self, statement: str, **parameters: Any) -> Any:
        async with self.database.transaction() as session:
            return (await session.execute(text(statement), parameters)).scalar()

    async def execute(self, statement: str, **parameters: Any) -> None:
        async with self.database.transaction() as session:
            await session.execute(text(statement), parameters)

    async def rows(self, statement: str, **parameters: Any) -> list[Any]:
        async with self.database.transaction() as session:
            return list((await session.execute(text(statement), parameters)).all())

    def proposer(self, texts: dict[UUID, JobUserTexts]) -> MemoryProposer:
        resources = self.media.resources
        resources.shared.setdefault(PROMPTS_KEY, StaticPrompts())
        sources = UserTextSources()

        async def load(session: AsyncSession, job_id: UUID) -> JobUserTexts | None:
            del session
            return texts.get(job_id)

        sources.register("itest", load)
        return MemoryProposer(
            transaction=resources.database.transaction,
            store_factory=SqlMemoryRepository,
            runtime=PlatformRuntimeSettings(resources.redis_store),
            extractor=extractor_for(resources),
            embedder=embedder_for(resources),
            sources=sources,
            clock=resources.clock,
            screen=SafetyMemoryScreen(resources),
        )


async def purge_memories(api: MediaApi) -> None:
    async with api.database.transaction() as session:
        await session.execute(text("DELETE FROM memories"))
        await session.execute(text("DELETE FROM system_settings WHERE key LIKE 'memory.%'"))
    store = api.resources.redis_store
    for key in (
        "memory.max_per_user",
        "memory.max_length",
        "memory.recall_token_budget",
        "memory.recall_limit",
        "memory.dedup_similarity_milli",
        "memory.proposals_per_job",
    ):
        await store.delete(store.keys.key("platform.setting", key))
