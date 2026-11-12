from collections.abc import Callable, Collection, Sequence
from contextlib import AbstractAsyncContextManager
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.ports import JobSnapshot, SourceKindName
from motionile.engine.ai.references.ports import RetrievedPassage, RetrievedPassages
from motionile.modules.generation.context_repository import SourceScope, SqlWebSearchRepository, WebSearchStore
from motionile.modules.generation.safety_adapter import ReferenceScreen
from motionile.modules.knowledge import Reranker
from motionile.modules.knowledge import RetrievedPassage as LibraryPassage

WEB_KIND: Final = "web"
KINDS: Final[dict[str, SourceKindName]] = {"url": "url", "document": "document", "web": "web"}

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StoreFactory = Callable[[AsyncSession], WebSearchStore]


class Library(Protocol):
    async def retrieve(  # noqa: PLR0913
        self,
        session: AsyncSession,
        *,
        user_id: UUID,
        source_ids: Collection[UUID],
        job_id: UUID | None,
        query_text: str,
        query_embedding: Sequence[float],
        token_budget: int,
        top_k: int,
        rerank: Reranker | None = None,
    ) -> list[LibraryPassage]: ...

    async def chunks_by_ids(
        self, session: AsyncSession, *, user_id: UUID, chunk_ids: Collection[UUID]
    ) -> dict[UUID, LibraryPassage]: ...


def in_scope(job: JobSnapshot, source_id: UUID, scopes: dict[UUID, SourceScope]) -> bool:
    scope = scopes.get(source_id)
    if scope is None:
        return False
    if scope.kind == WEB_KIND:
        return scope.job_id == job.id
    return scope.job_id is None and source_id in job.options.source_ids


def passage_of(item: LibraryPassage, scopes: dict[UUID, SourceScope]) -> RetrievedPassage:
    return RetrievedPassage(
        chunk_id=item.chunk_id,
        source_id=item.source_id,
        source_kind=KINDS[scopes[item.source_id].kind],
        source_title=item.source_title,
        source_uri=item.source_uri,
        heading=item.heading,
        text=item.text,
        token_count=item.token_count,
        flagged=item.flagged,
    )


def scoped(job: JobSnapshot, items: Sequence[LibraryPassage], scopes: dict[UUID, SourceScope]) -> RetrievedPassages:
    return RetrievedPassages(tuple(passage_of(item, scopes) for item in items if in_scope(job, item.source_id, scopes)))


class KnowledgeRetrieverAdapter:
    def __init__(
        self,
        transaction: Transaction,
        library: Library,
        store_factory: StoreFactory = SqlWebSearchRepository,
        reranker: Reranker | None = None,
        screen: ReferenceScreen | None = None,
    ) -> None:
        self._transaction = transaction
        self._library = library
        self._store_factory = store_factory
        self._reranker = reranker
        self._screen = screen

    async def _screened(self, job: JobSnapshot, found: RetrievedPassages, *, check: bool) -> RetrievedPassages:
        if self._screen is None or not found.items:
            return found
        return await self._screen.passages(job, found, check=check)

    async def retrieve(  # noqa: PLR0913
        self,
        job: JobSnapshot,
        *,
        query: str,
        embedding: Sequence[float],
        token_budget: int,
        top_k: int,
        rerank: bool,
    ) -> RetrievedPassages:
        async with self._transaction() as session:
            found = await self._library.retrieve(
                session,
                user_id=job.user_id,
                source_ids=job.options.source_ids,
                job_id=job.id,
                query_text=query,
                query_embedding=embedding,
                token_budget=token_budget,
                top_k=top_k,
                rerank=self._reranker if rerank else None,
            )
            scopes = await self._store_factory(session).source_scopes(job.user_id, {item.source_id for item in found})
        return await self._screened(job, scoped(job, found, scopes), check=True)

    async def passages_by_ids(self, job: JobSnapshot, chunk_ids: Sequence[UUID]) -> RetrievedPassages:
        if not chunk_ids:
            return RetrievedPassages()
        async with self._transaction() as session:
            found = await self._library.chunks_by_ids(session, user_id=job.user_id, chunk_ids=list(chunk_ids))
            source_ids = {item.source_id for item in found.values()}
            scopes = await self._store_factory(session).source_scopes(job.user_id, source_ids)
        ordered = [found[chunk_id] for chunk_id in dict.fromkeys(chunk_ids) if chunk_id in found]
        return await self._screened(job, scoped(job, ordered, scopes), check=False)
