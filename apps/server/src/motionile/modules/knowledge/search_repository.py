from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol
from uuid import UUID

from sqlalchemy import ColumnElement, Select, String, Text, cast, func, literal_column, or_, select, text
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.knowledge.domain import SourceStatus
from motionile.modules.knowledge.models import RagChunk, RagSource
from motionile.modules.knowledge.ports import RetrievedPassage

ITERATIVE_SCAN: Final = "relaxed_order"
MAX_SCAN_TUPLES: Final = 20_000
EF_SEARCH: Final = 100
TEXT_CONFIG: Final = literal_column("'simple'", String)
AND_OPERATOR: Final = " & "
OR_OPERATOR: Final = " | "


@dataclass(frozen=True, slots=True)
class RankedChunk:
    chunk_id: UUID
    flagged: bool


class SearchStore(Protocol):
    async def eligible_source_ids(
        self, user_id: UUID, source_ids: Collection[UUID], job_id: UUID | None
    ) -> list[UUID]: ...

    async def vector_ranking(
        self, user_id: UUID, source_ids: Sequence[UUID], embedding: Sequence[float], limit: int
    ) -> list[RankedChunk]: ...

    async def text_ranking(
        self, user_id: UUID, source_ids: Sequence[UUID], query: str, limit: int
    ) -> list[RankedChunk]: ...

    async def passages(self, user_id: UUID, chunk_ids: Collection[UUID]) -> dict[UUID, RetrievedPassage]: ...


def eligible_statement(user_id: UUID, source_ids: Collection[UUID], job_id: UUID | None) -> Select[UUID]:
    attached = RagSource.id.in_(list(source_ids)) & RagSource.job_id.is_(None)
    scope = or_(attached, RagSource.job_id == job_id) if job_id is not None else attached
    return select(RagSource.id).where(
        RagSource.user_id == user_id,
        RagSource.status == SourceStatus.READY.value,
        scope,
    )


def vector_statement(
    user_id: UUID, source_ids: Sequence[UUID], embedding: Sequence[float], limit: int
) -> Select[UUID, bool]:
    distance = RagChunk.embedding.cosine_distance(list(embedding))
    return (
        select(RagChunk.id, RagChunk.flagged)
        .where(RagChunk.user_id == user_id, RagChunk.source_id.in_(list(source_ids)))
        .order_by(distance)
        .limit(limit)
    )


def relaxed_query(query: str) -> ColumnElement[Any]:
    parsed = func.plainto_tsquery(TEXT_CONFIG, query, type_=TSQUERY)
    return cast(func.replace(cast(parsed, Text), AND_OPERATOR, OR_OPERATOR), TSQUERY)


def text_statement(user_id: UUID, source_ids: Sequence[UUID], query: str, limit: int) -> Select[UUID, bool]:
    tsquery = relaxed_query(query)
    rank = func.ts_rank_cd(RagChunk.content_tsv, tsquery)
    return (
        select(RagChunk.id, RagChunk.flagged)
        .where(
            RagChunk.user_id == user_id,
            RagChunk.source_id.in_(list(source_ids)),
            RagChunk.content_tsv.op("@@")(tsquery),
        )
        .order_by(rank.desc(), RagChunk.id)
        .limit(limit)
    )


def passages_statement(user_id: UUID, chunk_ids: Collection[UUID]) -> Select[RagChunk, RagSource]:
    return (
        select(RagChunk, RagSource)
        .join(RagSource, RagSource.id == RagChunk.source_id)
        .where(
            RagChunk.user_id == user_id,
            RagSource.user_id == user_id,
            RagChunk.id.in_(list(chunk_ids)),
        )
    )


def source_title(source: RagSource) -> str:
    if source.title:
        return source.title
    return source.uri or "Source"


class SqlSearchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def configure_scan(self) -> None:
        await self.session.execute(text(f"SET LOCAL hnsw.iterative_scan = {ITERATIVE_SCAN}"))
        await self.session.execute(text(f"SET LOCAL hnsw.max_scan_tuples = {int(MAX_SCAN_TUPLES)}"))
        await self.session.execute(text(f"SET LOCAL hnsw.ef_search = {int(EF_SEARCH)}"))

    async def eligible_source_ids(self, user_id: UUID, source_ids: Collection[UUID], job_id: UUID | None) -> list[UUID]:
        if not source_ids and job_id is None:
            return []
        return list(await self.session.scalars(eligible_statement(user_id, source_ids, job_id)))

    async def vector_ranking(
        self, user_id: UUID, source_ids: Sequence[UUID], embedding: Sequence[float], limit: int
    ) -> list[RankedChunk]:
        await self.configure_scan()
        rows = await self.session.execute(vector_statement(user_id, source_ids, embedding, limit))
        return [RankedChunk(row[0], row[1]) for row in rows]

    async def text_ranking(
        self, user_id: UUID, source_ids: Sequence[UUID], query: str, limit: int
    ) -> list[RankedChunk]:
        rows = await self.session.execute(text_statement(user_id, source_ids, query, limit))
        return [RankedChunk(row[0], row[1]) for row in rows]

    async def passages(self, user_id: UUID, chunk_ids: Collection[UUID]) -> dict[UUID, RetrievedPassage]:
        if not chunk_ids:
            return {}
        rows = await self.session.execute(passages_statement(user_id, chunk_ids))
        return {
            chunk.id: RetrievedPassage(
                chunk_id=chunk.id,
                source_id=source.id,
                source_title=source_title(source),
                source_uri=source.uri,
                heading=chunk.heading,
                text=chunk.content,
                token_count=chunk.token_count,
                flagged=chunk.flagged,
            )
            for chunk, source in rows
        }
