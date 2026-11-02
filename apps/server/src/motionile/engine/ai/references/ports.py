from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID

from motionile.engine.ai.memory.models import RecalledMemories
from motionile.engine.ai.ports import JobSnapshot, SkillUse, SourceKindName, SourceUse


class IsolationViolationError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class RetrievedPassage:
    chunk_id: UUID
    source_id: UUID
    source_kind: SourceKindName
    source_title: str
    source_uri: str | None
    heading: str | None
    text: str = field(repr=False)
    token_count: int
    flagged: bool


@dataclass(frozen=True, slots=True)
class RetrievedPassages:
    items: tuple[RetrievedPassage, ...] = ()

    @property
    def chunk_ids(self) -> tuple[UUID, ...]:
        return tuple(item.chunk_id for item in self.items)

    @property
    def total_tokens(self) -> int:
        return sum(item.token_count for item in self.items)


@dataclass(frozen=True, slots=True)
class WebPageSource:
    source_id: UUID
    title: str
    uri: str


@dataclass(frozen=True, slots=True)
class WebIngestResult:
    sources: tuple[WebPageSource, ...] = ()
    skipped: int = 0
    failed: int = 0


class MemoryRecall(Protocol):
    async def recall(
        self, job: JobSnapshot, *, query: str, topic: str | None, token_budget: int, limit: int
    ) -> RecalledMemories: ...

    async def by_ids(self, job: JobSnapshot, ids: Sequence[UUID]) -> RecalledMemories: ...


class KnowledgeRetriever(Protocol):
    async def retrieve(  # noqa: PLR0913
        self,
        job: JobSnapshot,
        *,
        query: str,
        embedding: Sequence[float],
        token_budget: int,
        top_k: int,
        rerank: bool,
    ) -> RetrievedPassages: ...

    async def passages_by_ids(self, job: JobSnapshot, chunk_ids: Sequence[UUID]) -> RetrievedPassages: ...


class WebSearchGateway(Protocol):
    async def search_and_ingest(self, job: JobSnapshot, *, query: str, topic: str | None) -> WebIngestResult: ...


class JobContextRecorder(Protocol):
    async def record(
        self,
        job_id: UUID,
        *,
        memories: Sequence[UUID],
        sources: Sequence[SourceUse],
        skills: Sequence[SkillUse],
    ) -> None: ...
