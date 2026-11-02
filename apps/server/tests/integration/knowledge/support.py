import json
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from httpx import AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.generation import job_options
from tests.integration.media_support import MediaApi
from tests.integration.test_auth import csrf

from motionile.core.config import KnowledgeSettings
from motionile.core.db import Database
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.modules.knowledge.dependencies import get_knowledge_service
from motionile.modules.knowledge.factory import build_knowledge_service, ingestion_runner_for
from motionile.modules.knowledge.fetch_client import CLIENT_KEY

BASE = "/v1/knowledge/sources"
DELETE_STATEMENTS = (
    "DELETE FROM job_sources",
    "DELETE FROM rag_chunks",
    "DELETE FROM rag_sources",
    "DELETE FROM jobs",
    "DELETE FROM assets WHERE kind = 'knowledge_document'",
    "DELETE FROM system_settings WHERE key LIKE 'knowledge.%' OR key LIKE 'rag.%' OR key LIKE 'search.%'",
)


@dataclass
class KnowledgeApi:
    media: MediaApi
    enqueued: list[UUID] = field(default_factory=list[UUID])

    @property
    def resources(self) -> Resources:
        return self.media.resources

    @property
    def database(self) -> Database:
        return self.media.database

    @property
    def primary(self) -> AsyncClient:
        return self.media.primary

    @property
    def other(self) -> AsyncClient:
        return self.media.other

    @property
    def primary_id(self) -> UUID:
        return self.media.primary_id

    @property
    def other_id(self) -> UUID:
        return self.media.other_id

    def rebind(self, *, allow_private_fetch: bool) -> None:
        resources = self.resources
        resources.settings = resources.settings.model_copy(
            update={"knowledge": KnowledgeSettings(allow_private_fetch_for_tests=allow_private_fetch)}
        )
        resources.provider_clients.pop(CLIENT_KEY, None)

        def enqueue(session: AsyncSession, source_id: UUID) -> None:
            del session
            self.enqueued.append(source_id)

        service = build_knowledge_service(resources, enqueue)
        self.media.app.dependency_overrides[get_knowledge_service] = lambda: service

    async def scalar(self, statement: str, **parameters: Any) -> Any:
        async with self.database.transaction() as session:
            return (await session.execute(text(statement), parameters)).scalar()

    async def rows(self, statement: str, **parameters: Any) -> list[Any]:
        async with self.database.transaction() as session:
            return list((await session.execute(text(statement), parameters)).all())

    async def execute(self, statement: str, **parameters: Any) -> None:
        async with self.database.transaction() as session:
            await session.execute(text(statement), parameters)

    async def set_runtime(self, key: str, value: object) -> None:
        await self.execute(
            "INSERT INTO system_settings (key, value, version) VALUES (:key, CAST(:value AS jsonb), 1) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
            key=key,
            value=json.dumps(value),
        )
        await self.resources.redis_store.delete(self.resources.redis_store.keys.key("platform.setting", key))

    async def seed_job(self, owner: UUID) -> UUID:
        job_id = new_id()
        options = json.dumps(job_options().model_dump(mode="json", by_alias=True))
        await self.execute(
            "INSERT INTO jobs (id, user_id, source, topic_id, query, options, status, credits_estimated, "
            "credits_reserved) VALUES (:id, :user, 'query', NULL, 'How do tides work?', CAST(:options AS jsonb), "
            "'planning', 140, 140)",
            id=job_id,
            user=owner,
            options=options,
        )
        return job_id

    async def run_ingestion(self) -> None:
        runner = ingestion_runner_for(self.resources)
        pending, self.enqueued = list(self.enqueued), []
        for source_id in pending:
            await runner.run(source_id)

    async def add_url(self, url: str, client: AsyncClient | None = None) -> Response:
        caller = client or self.primary
        return await caller.post(f"{BASE}/urls", json={"url": url}, headers=csrf(caller))

    async def upload(
        self, name: str, content: bytes, client: AsyncClient | None = None, *, title: str | None = None
    ) -> Response:
        caller = client or self.primary
        data = {"title": title} if title is not None else None
        return await caller.post(f"{BASE}/uploads", files={"file": (name, content)}, data=data, headers=csrf(caller))

    async def ingest_url(self, url: str, client: AsyncClient | None = None) -> dict[str, Any]:
        created = await self.add_url(url, client)
        assert created.status_code == 201, created.text
        await self.run_ingestion()
        return await self.get(created.json()["id"], client)

    async def ingest_upload(
        self, name: str, content: bytes, client: AsyncClient | None = None, *, title: str | None = None
    ) -> dict[str, Any]:
        created = await self.upload(name, content, client, title=title)
        assert created.status_code == 201, created.text
        await self.run_ingestion()
        return await self.get(created.json()["id"], client)

    async def get(self, source_id: str, client: AsyncClient | None = None) -> dict[str, Any]:
        caller = client or self.primary
        response = await caller.get(f"{BASE}/{source_id}")
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body


async def purge_knowledge(database: Database) -> None:
    async with database.transaction() as session:
        await session.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        for statement in DELETE_STATEMENTS:
            await session.execute(text(statement))
