import time
from collections.abc import Awaitable, Callable
from typing import Annotated, Final
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.dependencies import ResourcesDep
from motionile.core.errors import NotFoundError, UnauthorizedError, problem_responses
from motionile.core.ids import new_id
from motionile.core.resources import Resources
from motionile.core.schemas import ResponseModel, StrictModel
from motionile.engine.ai.llm.embeddings import hashed_vector
from motionile.modules.auth import CurrentPrincipalDep, enforce_csrf
from motionile.modules.knowledge import EMBEDDING_DIMENSIONS, RagSource, knowledge_service_for

MAX_SEED_SOURCES: Final = 10
MAX_CHUNKS_PER_SOURCE: Final = 1_000
MAX_RETRIEVE_SOURCES: Final = 10
SEEDED_MODEL: Final = "fake-embedding"
SEEDED_TOKENS_PER_CHUNK: Final = 24
DEFAULT_TOKEN_BUDGET: Final = 3_000
DEFAULT_TOP_K: Final = 8
MILLISECONDS: Final = 1_000

FIRST_WORDS: Final = ("rivers", "engines", "markets", "planets", "enzymes", "bridges", "climate", "circuits")
SECOND_WORDS: Final = ("tides", "gears", "prices", "orbits", "proteins", "cables", "storms", "signals")

SEED_CHUNKS_SQL: Final = text(
    """
    INSERT INTO rag_chunks (id, source_id, user_id, position, heading, content, token_count, flagged, embedding, model)
    SELECT
        gen_random_uuid(),
        source.id,
        :user_id,
        series.position,
        'Section ' || series.position,
        'Seeded passage ' || series.position || ' of ' || source.title || ' covers '
            || (CAST(:first_words AS text[]))[1 + series.position % 8]
            || ' and '
            || (CAST(:second_words AS text[]))[1 + (series.position / 8) % 8],
        :tokens,
        false,
        CAST(
            (
                SELECT array_agg(
                    CAST(mod(hashtextextended(source.id::text || ':' || series.position || ':' || dimension, 0), 2001)
                        AS real) / 1000
                    ORDER BY dimension
                )
                FROM generate_series(1, CAST(:dimensions AS integer)) AS dimension
            ) AS vector
        ),
        :model
    FROM rag_sources AS source
    CROSS JOIN generate_series(0, CAST(:per_source AS integer) - 1) AS series(position)
    WHERE source.id = ANY(CAST(:source_ids AS uuid[]))
    """
)

type Seeder = Callable[[UUID, int, int], Awaitable[list[UUID]]]
type Retriever = Callable[[UUID, "RetrieveRequest"], Awaitable["RetrieveResponse"]]


class SeedRequest(StrictModel):
    source_count: int = Field(ge=1, le=MAX_SEED_SOURCES)
    chunks_per_source: int = Field(ge=1, le=MAX_CHUNKS_PER_SOURCE)


class SeedResponse(ResponseModel):
    source_ids: list[UUID]
    chunk_count: int


class RetrieveRequest(StrictModel):
    source_ids: list[UUID] = Field(min_length=1, max_length=MAX_RETRIEVE_SOURCES)
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=DEFAULT_TOP_K, ge=1, le=20)
    token_budget: int = Field(default=DEFAULT_TOKEN_BUDGET, ge=1, le=20_000)


class RetrieveResponse(ResponseModel):
    passage_count: int
    elapsed_ms: float


async def seed_corpus(
    session: AsyncSession, resources: Resources, user_id: UUID, source_count: int, chunks_per_source: int
) -> list[UUID]:
    now = resources.clock.now()
    source_ids = [new_id() for _ in range(source_count)]
    session.add_all(
        RagSource(
            id=source_id,
            user_id=user_id,
            kind="url",
            uri=f"https://seed.invalid/{source_id}",
            title=f"Seeded source {number}",
            status="ready",
            chunk_count=chunks_per_source,
            token_count=chunks_per_source * SEEDED_TOKENS_PER_CHUNK,
            fetched_at=now,
        )
        for number, source_id in enumerate(source_ids, start=1)
    )
    await session.flush()
    await session.execute(
        SEED_CHUNKS_SQL,
        {
            "user_id": user_id,
            "tokens": SEEDED_TOKENS_PER_CHUNK,
            "dimensions": EMBEDDING_DIMENSIONS,
            "model": SEEDED_MODEL,
            "per_source": chunks_per_source,
            "first_words": list(FIRST_WORDS),
            "second_words": list(SECOND_WORDS),
            "source_ids": source_ids,
        },
    )
    await session.execute(text("ANALYZE rag_chunks"))
    return source_ids


def require_fake_providers(resources: ResourcesDep) -> Resources:
    if not resources.settings.is_fake_providers:
        raise NotFoundError
    return resources


FakeResourcesDep = Annotated[Resources, Depends(require_fake_providers)]


def caller_id(principal: CurrentPrincipalDep) -> UUID:
    if principal.user_id is None:
        raise UnauthorizedError(code="unauthenticated")
    return principal.user_id


CallerDep = Annotated[UUID, Depends(caller_id)]


def seeder_for(resources: FakeResourcesDep) -> Seeder:
    async def seed(user_id: UUID, source_count: int, chunks_per_source: int) -> list[UUID]:
        async with resources.database.transaction() as session:
            return await seed_corpus(session, resources, user_id, source_count, chunks_per_source)

    return seed


def retriever_for(resources: FakeResourcesDep) -> Retriever:
    async def retrieve(user_id: UUID, request: RetrieveRequest) -> RetrieveResponse:
        service = knowledge_service_for(resources)
        embedding = hashed_vector(request.query, EMBEDDING_DIMENSIONS)
        async with resources.database.transaction() as session:
            started = time.perf_counter()
            passages = await service.retrieve(
                session,
                user_id=user_id,
                source_ids=request.source_ids,
                job_id=None,
                query_text=request.query,
                query_embedding=embedding,
                token_budget=request.token_budget,
                top_k=request.top_k,
            )
            elapsed = (time.perf_counter() - started) * MILLISECONDS
        return RetrieveResponse(passage_count=len(passages), elapsed_ms=elapsed)

    return retrieve


SeederDep = Annotated[Seeder, Depends(seeder_for)]
RetrieverDep = Annotated[Retriever, Depends(retriever_for)]

knowledge_test_router = APIRouter(prefix="/knowledge", tags=["test_support"], dependencies=[Depends(enforce_csrf)])


@knowledge_test_router.post(
    "/seed",
    response_model=SeedResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Insert ready sources with deterministic fake-embedded chunks for the caller",
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_404_NOT_FOUND),
)
async def seed_knowledge(body: SeedRequest, user_id: CallerDep, seed: SeederDep) -> SeedResponse:
    source_ids = await seed(user_id, body.source_count, body.chunks_per_source)
    return SeedResponse(source_ids=source_ids, chunk_count=body.source_count * body.chunks_per_source)


@knowledge_test_router.post(
    "/retrieve",
    response_model=RetrieveResponse,
    status_code=status.HTTP_200_OK,
    summary="Run the retrieval query for the caller over their sources and return only the timing and the count",
    responses=problem_responses(status.HTTP_401_UNAUTHORIZED, status.HTTP_404_NOT_FOUND),
)
async def retrieve_knowledge(body: RetrieveRequest, user_id: CallerDep, retrieve: RetrieverDep) -> RetrieveResponse:
    return await retrieve(user_id, body)
