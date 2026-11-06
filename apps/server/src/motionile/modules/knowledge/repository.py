from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import Select, delete, func, insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor, keyset_page
from motionile.modules.knowledge.domain import SourceKind, SourceStatus
from motionile.modules.knowledge.models import RagChunk, RagSource

FRESH_ROWS = {"populate_existing": True}
QUOTA_LOCK_NAMESPACE = "knowledge.quota"
INSERT_BATCH = 100
HASH_CONSTRAINT = "ix_rag_sources_user_id_content_sha256"
URI_CONSTRAINT = "ix_rag_sources_user_id_uri"
OPEN_STATUSES = (SourceStatus.PENDING.value, SourceStatus.INGESTING.value)


class DuplicateContentError(Exception):
    pass


class DuplicateUriError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class SourceFilter:
    kind: str | None = None
    status: str | None = None


@dataclass(frozen=True, slots=True)
class NewSource:
    id: UUID
    user_id: UUID
    kind: SourceKind
    uri: str | None
    title: str | None
    asset_id: UUID | None = None
    job_id: UUID | None = None
    expires_at: datetime | None = None
    content_type: str | None = None
    byte_size: int | None = None


@dataclass(frozen=True, slots=True)
class NewChunk:
    position: int
    heading: str | None
    content: str
    token_count: int
    flagged: bool
    embedding: list[float]
    id: UUID | None = None


@dataclass(frozen=True, slots=True)
class ReadyValues:
    title: str
    content_sha256: bytes
    content_type: str | None
    byte_size: int
    chunk_count: int
    token_count: int
    fetched_at: datetime


type StoreFactory = Callable[[AsyncSession], KnowledgeStore]


class KnowledgeStore(Protocol):
    async def lock_quota(self, user_id: UUID) -> None: ...

    async def count_sources(self, user_id: UUID) -> int: ...

    async def count_chunks(self, user_id: UUID) -> int: ...

    async def count_other_chunks(self, user_id: UUID, source_id: UUID) -> int: ...

    async def insert_source(self, row: NewSource) -> RagSource: ...

    async def get_owned(self, user_id: UUID, source_id: UUID) -> RagSource | None: ...

    async def get_for_ingest(self, source_id: UUID) -> RagSource | None: ...

    async def page_sources(
        self, user_id: UUID, source_filter: SourceFilter, cursor: Cursor | None, limit: int
    ) -> list[RagSource]: ...

    async def claim_for_ingest(self, source_id: UUID) -> RagSource | None: ...

    async def queue_refresh(self, user_id: UUID, source_id: UUID) -> RagSource | None: ...

    async def find_duplicate(self, user_id: UUID, content_sha256: bytes, excluding: UUID) -> RagSource | None: ...

    async def mark_ready(self, source_id: UUID, values: ReadyValues) -> bool: ...

    async def mark_unchanged(self, source_id: UUID, fetched_at: datetime) -> bool: ...

    async def mark_failed(self, source_id: UUID, code: str, message: str) -> bool: ...

    async def replace_chunks(self, source_id: UUID, user_id: UUID, chunks: Sequence[NewChunk], model: str) -> None: ...

    async def delete_source(self, user_id: UUID, source_id: UUID) -> RagSource | None: ...

    async def page_chunks(self, user_id: UUID, source_id: UUID, offset: int, limit: int) -> list[RagChunk]: ...

    async def sources_of(self, user_id: UUID) -> list[RagSource]: ...

    async def chunk_texts(self, user_id: UUID, source_id: UUID) -> list[str]: ...

    async def delete_all_of(self, user_id: UUID) -> int: ...

    async def purge_expired_web(self, now: datetime, limit: int) -> int: ...

    async def delete_unfinished_web(self, user_id: UUID, job_id: UUID, keep: Sequence[UUID]) -> int: ...

    async def web_sources_of_job(self, user_id: UUID, job_id: UUID) -> list[RagSource]: ...

    async def fail_stalled(self, before: datetime, code: str, message: str) -> int: ...


def apply_filter(statement: Select[Any], source_filter: SourceFilter) -> Select[Any]:
    if source_filter.kind is not None:
        statement = statement.where(RagSource.kind == source_filter.kind)
    if source_filter.status is not None:
        statement = statement.where(RagSource.status == source_filter.status)
    return statement


def library_of(user_id: UUID) -> tuple[Any, ...]:
    return (RagSource.user_id == user_id, RagSource.job_id.is_(None))


class SqlKnowledgeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def lock_quota(self, user_id: UUID) -> None:
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
            {"name": f"{QUOTA_LOCK_NAMESPACE}:{user_id}"},
        )

    async def count_sources(self, user_id: UUID) -> int:
        statement = select(func.count()).select_from(RagSource).where(*library_of(user_id))
        return int(await self.session.scalar(statement) or 0)

    async def count_chunks(self, user_id: UUID) -> int:
        statement = select(func.coalesce(func.sum(RagSource.chunk_count), 0)).where(*library_of(user_id))
        return int(await self.session.scalar(statement) or 0)

    async def count_other_chunks(self, user_id: UUID, source_id: UUID) -> int:
        statement = (
            select(func.coalesce(func.sum(RagSource.chunk_count), 0))
            .where(*library_of(user_id), RagSource.id != source_id)
            .execution_options(**FRESH_ROWS)
        )
        return int(await self.session.scalar(statement) or 0)

    async def insert_source(self, row: NewSource) -> RagSource:
        source = RagSource(
            id=row.id,
            user_id=row.user_id,
            job_id=row.job_id,
            kind=row.kind.value,
            uri=row.uri,
            title=row.title,
            status=SourceStatus.PENDING.value,
            asset_id=row.asset_id,
            content_type=row.content_type,
            byte_size=row.byte_size,
            chunk_count=0,
            token_count=0,
            expires_at=row.expires_at,
        )
        try:
            async with self.session.begin_nested():
                self.session.add(source)
                await self.session.flush()
        except IntegrityError as error:
            if URI_CONSTRAINT in str(error.orig):
                raise DuplicateUriError from error
            raise
        await self.session.refresh(source)
        return source

    async def get_owned(self, user_id: UUID, source_id: UUID) -> RagSource | None:
        statement = (
            select(RagSource).where(RagSource.id == source_id, *library_of(user_id)).execution_options(**FRESH_ROWS)
        )
        return await self.session.scalar(statement)

    async def get_for_ingest(self, source_id: UUID) -> RagSource | None:
        statement = select(RagSource).where(RagSource.id == source_id).execution_options(**FRESH_ROWS)
        return await self.session.scalar(statement)

    async def page_sources(
        self, user_id: UUID, source_filter: SourceFilter, cursor: Cursor | None, limit: int
    ) -> list[RagSource]:
        statement = apply_filter(select(RagSource).where(*library_of(user_id)), source_filter)
        paged = keyset_page(statement, created_at=RagSource.created_at, id_=RagSource.id, cursor=cursor, limit=limit)
        return list(await self.session.scalars(paged.execution_options(**FRESH_ROWS)))

    async def claim_for_ingest(self, source_id: UUID) -> RagSource | None:
        statement = (
            update(RagSource)
            .where(RagSource.id == source_id, RagSource.status.in_(OPEN_STATUSES))
            .values(status=SourceStatus.INGESTING.value, error_code=None, error=None)
            .returning(RagSource)
            .execution_options(**FRESH_ROWS)
        )
        return await self.session.scalar(statement)

    async def queue_refresh(self, user_id: UUID, source_id: UUID) -> RagSource | None:
        statement = (
            update(RagSource)
            .where(
                RagSource.id == source_id,
                *library_of(user_id),
                RagSource.kind == SourceKind.URL.value,
                RagSource.status.in_((SourceStatus.READY.value, SourceStatus.FAILED.value)),
            )
            .values(status=SourceStatus.PENDING.value, error_code=None, error=None)
            .returning(RagSource)
            .execution_options(**FRESH_ROWS)
        )
        return await self.session.scalar(statement)

    async def find_duplicate(self, user_id: UUID, content_sha256: bytes, excluding: UUID) -> RagSource | None:
        statement = (
            select(RagSource)
            .where(
                *library_of(user_id),
                RagSource.content_sha256 == content_sha256,
                RagSource.id != excluding,
            )
            .limit(1)
            .execution_options(**FRESH_ROWS)
        )
        return await self.session.scalar(statement)

    async def mark_ready(self, source_id: UUID, values: ReadyValues) -> bool:
        statement = (
            update(RagSource)
            .where(RagSource.id == source_id, RagSource.status == SourceStatus.INGESTING.value)
            .values(
                status=SourceStatus.READY.value,
                title=values.title,
                content_sha256=values.content_sha256,
                content_type=values.content_type,
                byte_size=values.byte_size,
                chunk_count=values.chunk_count,
                token_count=values.token_count,
                fetched_at=values.fetched_at,
                error_code=None,
                error=None,
            )
            .returning(RagSource.id)
        )
        try:
            async with self.session.begin_nested():
                updated = await self.session.scalar(statement)
        except IntegrityError as error:
            if HASH_CONSTRAINT in str(error.orig):
                raise DuplicateContentError from error
            raise
        return updated is not None

    async def mark_unchanged(self, source_id: UUID, fetched_at: datetime) -> bool:
        statement = (
            update(RagSource)
            .where(RagSource.id == source_id, RagSource.status == SourceStatus.INGESTING.value)
            .values(status=SourceStatus.READY.value, fetched_at=fetched_at, error_code=None, error=None)
            .returning(RagSource.id)
        )
        return await self.session.scalar(statement) is not None

    async def mark_failed(self, source_id: UUID, code: str, message: str) -> bool:
        statement = (
            update(RagSource)
            .where(RagSource.id == source_id, RagSource.status.in_(OPEN_STATUSES))
            .values(status=SourceStatus.FAILED.value, error_code=code, error=message)
            .returning(RagSource.id)
        )
        return await self.session.scalar(statement) is not None

    async def replace_chunks(self, source_id: UUID, user_id: UUID, chunks: Sequence[NewChunk], model: str) -> None:
        await self.session.execute(delete(RagChunk).where(RagChunk.source_id == source_id, RagChunk.user_id == user_id))
        for start in range(0, len(chunks), INSERT_BATCH):
            rows = [
                {
                    "id": chunk.id or new_id(),
                    "source_id": source_id,
                    "user_id": user_id,
                    "position": chunk.position,
                    "heading": chunk.heading,
                    "content": chunk.content,
                    "token_count": chunk.token_count,
                    "flagged": chunk.flagged,
                    "embedding": chunk.embedding,
                    "model": model,
                }
                for chunk in chunks[start : start + INSERT_BATCH]
            ]
            await self.session.execute(insert(RagChunk), rows)

    async def delete_source(self, user_id: UUID, source_id: UUID) -> RagSource | None:
        source = await self.get_owned(user_id, source_id)
        if source is None:
            return None
        await self.session.execute(delete(RagSource).where(RagSource.id == source_id, RagSource.user_id == user_id))
        return source

    async def page_chunks(self, user_id: UUID, source_id: UUID, offset: int, limit: int) -> list[RagChunk]:
        statement = (
            select(RagChunk)
            .where(RagChunk.user_id == user_id, RagChunk.source_id == source_id, RagChunk.position >= offset)
            .order_by(RagChunk.position)
            .limit(limit + 1)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self.session.scalars(statement))

    async def sources_of(self, user_id: UUID) -> list[RagSource]:
        statement = (
            select(RagSource)
            .where(*library_of(user_id))
            .order_by(RagSource.created_at, RagSource.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self.session.scalars(statement))

    async def chunk_texts(self, user_id: UUID, source_id: UUID) -> list[str]:
        statement = (
            select(RagChunk.content)
            .where(RagChunk.user_id == user_id, RagChunk.source_id == source_id)
            .order_by(RagChunk.position)
        )
        return list(await self.session.scalars(statement))

    async def delete_all_of(self, user_id: UUID) -> int:
        result = await self.session.execute(
            delete(RagSource).where(RagSource.user_id == user_id).returning(RagSource.id)
        )
        return len(result.all())

    async def purge_expired_web(self, now: datetime, limit: int) -> int:
        expired = (
            select(RagSource.id)
            .where(RagSource.kind == SourceKind.WEB.value, RagSource.expires_at <= now)
            .order_by(RagSource.expires_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        result = await self.session.execute(delete(RagSource).where(RagSource.id.in_(expired)).returning(RagSource.id))
        return len(result.all())

    async def delete_unfinished_web(self, user_id: UUID, job_id: UUID, keep: Sequence[UUID]) -> int:
        statement = delete(RagSource).where(
            RagSource.user_id == user_id,
            RagSource.job_id == job_id,
            RagSource.kind == SourceKind.WEB.value,
            RagSource.id.not_in(list(keep)),
        )
        result = await self.session.execute(statement.returning(RagSource.id))
        return len(result.all())

    async def web_sources_of_job(self, user_id: UUID, job_id: UUID) -> list[RagSource]:
        statement = (
            select(RagSource)
            .where(
                RagSource.user_id == user_id,
                RagSource.job_id == job_id,
                RagSource.kind == SourceKind.WEB.value,
            )
            .order_by(RagSource.created_at, RagSource.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self.session.scalars(statement))

    async def fail_stalled(self, before: datetime, code: str, message: str) -> int:
        statement = (
            update(RagSource)
            .where(RagSource.status.in_(OPEN_STATUSES), RagSource.updated_at < before)
            .values(status=SourceStatus.FAILED.value, error_code=code, error=message)
            .returning(RagSource.id)
        )
        return len((await self.session.execute(statement)).all())
