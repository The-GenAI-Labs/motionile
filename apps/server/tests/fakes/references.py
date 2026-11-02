from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from motionile.engine.ai.memory.models import MemoryKindName, RecalledMemories, RecalledMemory
from motionile.engine.ai.ports import (
    JobSnapshot,
    LoadedSkill,
    SkillLayer,
    SkillSummary,
    SkillUse,
    SourceKindName,
    SourceUse,
)
from motionile.engine.ai.references.ports import RetrievedPassage, RetrievedPassages, WebIngestResult, WebPageSource
from motionile.engine.ai.skills.ports import PinnedSkill


def memory_item(content: str, kind: MemoryKindName = "preference", tokens: int = 12) -> RecalledMemory:
    return RecalledMemory(id=uuid4(), kind=kind, content=content, token_count=tokens)


def passage(  # noqa: PLR0913
    text: str,
    *,
    source_id: UUID | None = None,
    kind: SourceKindName = "document",
    title: str = "Field notes",
    uri: str | None = None,
    heading: str | None = None,
    flagged: bool = False,
    tokens: int = 40,
) -> RetrievedPassage:
    return RetrievedPassage(
        chunk_id=uuid4(),
        source_id=source_id or uuid4(),
        source_kind=kind,
        source_title=title,
        source_uri=uri,
        heading=heading,
        text=text,
        token_count=tokens,
        flagged=flagged,
    )


class FakeMemoryRecall:
    def __init__(self, *items: RecalledMemory, failure: Exception | None = None) -> None:
        self.items = items
        self.failure = failure
        self.calls: list[dict[str, object]] = []
        self.lookups: list[tuple[UUID, list[UUID]]] = []

    def forget(self, memory_id: UUID) -> None:
        self.items = tuple(item for item in self.items if item.id != memory_id)

    async def by_ids(self, job: JobSnapshot, ids: Sequence[UUID]) -> RecalledMemories:
        self.lookups.append((job.user_id, list(ids)))
        by_id = {item.id: item for item in self.items}
        return RecalledMemories.of([by_id[memory_id] for memory_id in ids if memory_id in by_id])

    async def recall(
        self, job: JobSnapshot, *, query: str, topic: str | None, token_budget: int, limit: int
    ) -> RecalledMemories:
        self.calls.append(
            {"user_id": job.user_id, "query": query, "topic": topic, "token_budget": token_budget, "limit": limit}
        )
        if self.failure is not None:
            raise self.failure
        return RecalledMemories.of(self.items)


class FakeKnowledgeRetriever:
    def __init__(self, *passages: RetrievedPassage, failure: Exception | None = None) -> None:
        self.passages = list(passages)
        self.failure = failure
        self.retrievals: list[dict[str, object]] = []
        self.lookups: list[list[UUID]] = []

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
        self.retrievals.append(
            {
                "user_id": job.user_id,
                "query": query,
                "dimensions": len(embedding),
                "token_budget": token_budget,
                "top_k": top_k,
                "rerank": rerank,
            }
        )
        if self.failure is not None:
            raise self.failure
        return RetrievedPassages(tuple(self.passages))

    async def passages_by_ids(self, job: JobSnapshot, chunk_ids: Sequence[UUID]) -> RetrievedPassages:
        del job
        self.lookups.append(list(chunk_ids))
        wanted = set(chunk_ids)
        return RetrievedPassages(tuple(item for item in self.passages if item.chunk_id in wanted))


class FakeWebSearchGateway:
    def __init__(self, *pages: WebPageSource, failure: Exception | None = None) -> None:
        self.pages = pages
        self.failure = failure
        self.calls: list[tuple[str, str | None]] = []

    async def search_and_ingest(self, job: JobSnapshot, *, query: str, topic: str | None) -> WebIngestResult:
        del job
        self.calls.append((query, topic))
        if self.failure is not None:
            raise self.failure
        return WebIngestResult(sources=tuple(self.pages))


@dataclass
class RecordedContext:
    job_id: UUID
    memories: tuple[UUID, ...]
    sources: tuple[SourceUse, ...]
    skills: tuple[SkillUse, ...]


@dataclass
class FakeRecorder:
    records: list[RecordedContext] = field(default_factory=list[RecordedContext])

    async def record(
        self, job_id: UUID, *, memories: Sequence[UUID], sources: Sequence[SourceUse], skills: Sequence[SkillUse]
    ) -> None:
        self.records.append(RecordedContext(job_id, tuple(memories), tuple(sources), tuple(skills)))


@dataclass(frozen=True, slots=True)
class UserCandidate:
    skill_id: UUID
    summary: SkillSummary


def user_summary(
    slug: str,
    layer: SkillLayer,
    *,
    tokens: int = 200,
    similarity: float | None = 0.5,
    description: str | None = None,
) -> SkillSummary:
    return SkillSummary(
        slug=slug,
        name=slug.replace("-", " ").title(),
        description=description or f"The {slug} guide.",
        layer=layer,
        version_id=uuid4(),
        token_count=tokens,
        similarity=similarity,
    )


def user_loaded(summary: SkillSummary, body: str | None = None, tokens: dict[str, str] | None = None) -> LoadedSkill:
    text = body or f"Guidance of the {summary.slug} skill."
    return LoadedSkill(summary=summary, body=text, tokens=tokens or {}, token_count=summary.token_count)


class StaticUserSkills:
    def __init__(self, *skills: tuple[UUID, SkillSummary, LoadedSkill]) -> None:
        self.skills = list(skills)
        self.candidate_calls: list[tuple[UUID, SkillLayer, int]] = []
        self.load_calls: list[tuple[UUID, list[UUID]]] = []
        self.missing: set[UUID] = set()

    @classmethod
    def of(cls, *summaries: SkillSummary, bodies: dict[str, str] | None = None) -> "StaticUserSkills":
        return cls(
            *((uuid4(), summary, user_loaded(summary, (bodies or {}).get(summary.slug))) for summary in summaries)
        )

    def id_of(self, slug: str) -> UUID:
        return next(skill_id for skill_id, summary, _ in self.skills if summary.slug == slug)

    async def candidates(
        self, user_id: UUID, layer: SkillLayer, embedding: Sequence[float], limit: int
    ) -> list[UserCandidate]:
        del embedding
        self.candidate_calls.append((user_id, layer, limit))
        return [
            UserCandidate(skill_id, summary)
            for skill_id, summary, _ in self.skills
            if summary.layer is layer and summary.version_id not in self.missing
        ][:limit]

    async def load(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadedSkill]:
        self.load_calls.append((user_id, list(version_ids)))
        return [
            loaded
            for _, summary, loaded in self.skills
            if summary.version_id in version_ids and summary.version_id not in self.missing
        ]


class StaticPins:
    def __init__(self, *pins: PinnedSkill) -> None:
        self.pins = {pin.skill_id: pin for pin in pins}
        self.calls: list[tuple[UUID, list[UUID]]] = []

    async def resolve(self, user_id: UUID, skill_ids: Sequence[UUID]) -> list[PinnedSkill]:
        self.calls.append((user_id, list(skill_ids)))
        return [self.pins[skill_id] for skill_id in skill_ids if skill_id in self.pins]
