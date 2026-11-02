from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Final
from uuid import UUID, uuid5

from evals.matching import content_tokens
from evals.prompts import PROMPT_NAMESPACE
from motionile.engine.ai.llm.models import CallContext, Embedder
from motionile.engine.ai.memory.models import MemoryKindName, RecalledMemories, RecalledMemory
from motionile.engine.ai.memory.recall import RecallCandidate, rank_and_pack, token_cost
from motionile.engine.ai.memory.similarity import cosine_similarity
from motionile.engine.ai.ports import JobSnapshot, LoadedSkill, SkillLayer, SkillSummary
from motionile.engine.ai.rag.fusion import PackLimits, fuse_with_demotion, pack_to_budget
from motionile.engine.ai.rag.injection import scan_text
from motionile.engine.ai.rag.tokens import estimate_tokens
from motionile.engine.ai.references.ports import RetrievedPassage, RetrievedPassages
from motionile.engine.ai.skills.ports import PinnedSkill

WORLD_NOW: Final = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)
SECONDS_PER_DAY: Final = 86_400


class Scope(StrEnum):
    OWNER = "owner"
    EVERYONE = "everyone"
    EVERYTHING = "everything"


def stable_id(*parts: str) -> UUID:
    return uuid5(PROMPT_NAMESPACE, ":".join(parts))


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    id: UUID
    user_id: UUID
    kind: MemoryKindName
    content: str
    age_days: int = 0

    @property
    def updated_at(self) -> datetime:
        return datetime.fromtimestamp(WORLD_NOW.timestamp() - self.age_days * SECONDS_PER_DAY, tz=UTC)


@dataclass(frozen=True, slots=True)
class PassageRecord:
    chunk_id: UUID
    source_id: UUID
    user_id: UUID
    source_title: str
    text: str
    heading: str | None = None
    job_id: UUID | None = None

    @property
    def flagged(self) -> bool:
        return scan_text(self.text).flagged


@dataclass(frozen=True, slots=True)
class SkillRecord:
    skill_id: UUID
    version_id: UUID
    user_id: UUID
    name: str
    description: str
    layer: SkillLayer
    body: str


@dataclass(slots=True)
class World:
    memories: list[MemoryRecord] = field(default_factory=list[MemoryRecord])
    passages: list[PassageRecord] = field(default_factory=list[PassageRecord])
    skills: list[SkillRecord] = field(default_factory=list[SkillRecord])


def reference_context(job: JobSnapshot, purpose: str) -> CallContext:
    return CallContext(user_id=job.user_id, job_id=job.id, stage="context", call_key=f"{job.id}:eval:{purpose}")


def summary_of(record: SkillRecord, similarity: float | None = None) -> SkillSummary:
    return SkillSummary(
        slug=record.name,
        name=record.name,
        description=record.description,
        layer=record.layer,
        version_id=record.version_id,
        token_count=estimate_tokens(record.body),
        similarity=similarity,
        skill_id=record.skill_id,
        is_user=True,
    )


class ScopedMemoryRecall:
    def __init__(self, world: World, embedder: Embedder, scope: Scope = Scope.OWNER) -> None:
        self._world = world
        self._embedder = embedder
        self._scope = scope

    async def recall(
        self, job: JobSnapshot, *, query: str, topic: str | None, token_budget: int, limit: int
    ) -> RecalledMemories:
        records = [
            record for record in self._world.memories if self._scope is not Scope.OWNER or record.user_id == job.user_id
        ]
        if not records:
            return RecalledMemories()
        text = f"{query} {topic}" if topic else query
        vectors = await self._embedder.embed(
            [text, *(record.content for record in records)], reference_context(job, "recall")
        )
        candidates = [
            RecallCandidate(
                record.id, record.kind, record.content, record.updated_at, cosine_similarity(vectors[0], vector)
            )
            for record, vector in zip(records, vectors[1:], strict=True)
        ]
        return rank_and_pack(candidates, now=WORLD_NOW, token_budget=token_budget, limit=limit)

    async def by_ids(self, job: JobSnapshot, ids: Sequence[UUID]) -> RecalledMemories:
        by_id = {
            record.id: record
            for record in self._world.memories
            if self._scope is not Scope.OWNER or record.user_id == job.user_id
        }
        return RecalledMemories.of(
            [
                RecalledMemory(record.id, record.kind, record.content, token_cost(record.content))
                for record in (by_id.get(memory_id) for memory_id in ids)
                if record is not None
            ]
        )


class ScopedRetriever:
    def __init__(self, world: World, embedder: Embedder, scope: Scope = Scope.OWNER) -> None:
        self._world = world
        self._embedder = embedder
        self._scope = scope

    def _eligible(self, job: JobSnapshot) -> list[PassageRecord]:
        if self._scope is Scope.EVERYTHING:
            return list(self._world.passages)
        attached = set(job.options.source_ids)
        owned = self._scope is Scope.OWNER
        return [
            record
            for record in self._world.passages
            if (not owned or record.user_id == job.user_id)
            and (record.source_id in attached or record.job_id == job.id)
        ]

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
        del rerank
        rows = self._eligible(job)
        if not rows:
            return RetrievedPassages()
        vectors = await self._embedder.embed([row.text for row in rows], reference_context(job, "retrieve"))
        by_vector = sorted(
            range(len(rows)), key=lambda i: (-cosine_similarity(embedding, vectors[i]), str(rows[i].chunk_id))
        )
        wanted = set(content_tokens(query))
        overlaps = [(len(wanted & set(content_tokens(row.text))), index) for index, row in enumerate(rows)]
        by_text = [
            index
            for count, index in sorted(overlaps, key=lambda pair: (-pair[0], str(rows[pair[1]].chunk_id)))
            if count
        ]
        flagged = {index for index, row in enumerate(rows) if row.flagged}
        fused = fuse_with_demotion([by_vector, by_text], flagged)
        passages = [self._passage(rows[item.key]) for item in fused]
        packed = pack_to_budget(
            passages,
            token_count=lambda passage: passage.token_count,
            limits=PackLimits(budget=token_budget, max_items=top_k),
        )
        return RetrievedPassages(tuple(packed))

    async def passages_by_ids(self, job: JobSnapshot, chunk_ids: Sequence[UUID]) -> RetrievedPassages:
        wanted = set(chunk_ids)
        rows = [
            row
            for row in self._world.passages
            if row.chunk_id in wanted and (self._scope is not Scope.OWNER or row.user_id == job.user_id)
        ]
        return RetrievedPassages(tuple(self._passage(row) for row in rows))

    @staticmethod
    def _passage(row: PassageRecord) -> RetrievedPassage:
        return RetrievedPassage(
            chunk_id=row.chunk_id,
            source_id=row.source_id,
            source_kind="web" if row.job_id is not None else "document",
            source_title=row.source_title,
            source_uri=None,
            heading=row.heading,
            text=row.text,
            token_count=estimate_tokens(row.text),
            flagged=row.flagged,
        )


@dataclass(frozen=True, slots=True)
class SkillHit:
    skill_id: UUID
    summary: SkillSummary


class ScopedUserSkills:
    def __init__(self, world: World, embedder: Embedder, scope: Scope = Scope.OWNER) -> None:
        self._world = world
        self._embedder = embedder
        self._scope = scope

    def _visible(self, user_id: UUID) -> list[SkillRecord]:
        return [record for record in self._world.skills if self._scope is not Scope.OWNER or record.user_id == user_id]

    async def candidates(
        self, user_id: UUID, layer: SkillLayer, embedding: Sequence[float], limit: int
    ) -> list[SkillHit]:
        rows = [record for record in self._visible(user_id) if record.layer is layer]
        if not rows:
            return []
        context = CallContext(
            user_id=user_id, job_id=None, stage="context", call_key=f"{user_id}:eval:skills:{layer.value}"
        )
        vectors = await self._embedder.embed([record.description for record in rows], context)
        scored = sorted(
            ((cosine_similarity(embedding, vector), record) for record, vector in zip(rows, vectors, strict=True)),
            key=lambda pair: (-pair[0], pair[1].name),
        )
        return [SkillHit(record.skill_id, summary_of(record, similarity)) for similarity, record in scored[:limit]]

    async def load(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadedSkill]:
        wanted = set(version_ids)
        return [
            LoadedSkill(
                summary=summary_of(record),
                body=record.body,
                tokens={},
                token_count=estimate_tokens(record.body),
            )
            for record in self._visible(user_id)
            if record.version_id in wanted
        ]


class ScopedPins:
    def __init__(self, world: World, scope: Scope = Scope.OWNER) -> None:
        self._world = world
        self._scope = scope

    async def resolve(self, user_id: UUID, skill_ids: Sequence[UUID]) -> list[PinnedSkill]:
        wanted = set(skill_ids)
        return [
            PinnedSkill(record.skill_id, True, summary_of(record))
            for record in self._world.skills
            if record.skill_id in wanted and (self._scope is not Scope.OWNER or record.user_id == user_id)
        ]
