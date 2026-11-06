from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.engine.ai.ports import SkillLayer
from motionile.modules.generation.context_repository import CitationRow, UsedMemoryRow, UsedSkillRow, UsedSourceRow
from motionile.modules.generation.feedback_repository import NewFeedback
from motionile.modules.generation.models import JobFeedback
from motionile.modules.knowledge import SourceNotFoundError, SourceNotReadyError
from motionile.modules.skills import LAYER_LIMITS, PinFailure, PinFailureCode, PinValidation, ResolvedPin

LIMIT_CODES = {
    SkillLayer.STYLE: PinFailureCode.STYLE_LIMIT,
    SkillLayer.VISUAL: PinFailureCode.VISUAL_LIMIT,
    SkillLayer.DOMAIN: PinFailureCode.DOMAIN_LIMIT,
    SkillLayer.FORMAT: PinFailureCode.FORMAT_LIMIT,
}


class FakeSources:
    def __init__(self) -> None:
        self.owners: dict[UUID, UUID] = {}
        self.pending: set[UUID] = set()
        self.checked: list[list[UUID]] = []

    def add(self, owner: UUID, *, ready: bool = True) -> UUID:
        source_id = new_id()
        self.owners[source_id] = owner
        if not ready:
            self.pending.add(source_id)
        return source_id

    async def require_ready(self, session: AsyncSession, user_id: UUID, source_ids: Sequence[UUID]) -> None:
        del session
        self.checked.append(list(source_ids))
        for source_id in source_ids:
            if self.owners.get(source_id) != user_id:
                raise SourceNotFoundError
            if source_id in self.pending:
                raise SourceNotReadyError


class FakePins:
    def __init__(self) -> None:
        self.skills: dict[UUID, tuple[UUID, ResolvedPin]] = {}
        self.disabled: set[UUID] = set()
        self.unready: set[UUID] = set()
        self.budgets: list[int] = []

    def add(self, owner: UUID | None, slug: str, layer: SkillLayer, *, tokens: int = 100) -> UUID:
        skill_id = new_id()
        pin = ResolvedPin(skill_id, new_id(), slug, layer, tokens, is_user=owner is not None)
        self.skills[skill_id] = (owner or new_id(), pin)
        return skill_id

    async def validate(
        self, session: AsyncSession, user_id: UUID, pinned_ids: Sequence[UUID], token_budget: int
    ) -> PinValidation:
        del session
        self.budgets.append(token_budget)
        if len(set(pinned_ids)) != len(pinned_ids):
            return PinValidation((), PinFailure(PinFailureCode.DUPLICATE, pinned_ids[0]))
        pins: list[ResolvedPin] = []
        for skill_id in pinned_ids:
            failure = self._failure(user_id, skill_id)
            if failure is not None:
                return PinValidation((), failure)
            pins.append(self.skills[skill_id][1])
        for layer, limit in LAYER_LIMITS.items():
            if sum(pin.layer is layer for pin in pins) > limit:
                return PinValidation((), PinFailure(LIMIT_CODES[layer]))
        total = sum(pin.token_count for pin in pins)
        if total > token_budget:
            return PinValidation((), PinFailure(PinFailureCode.BUDGET_EXCEEDED), total)
        return PinValidation(tuple(pins), None, total)

    def _failure(self, user_id: UUID, skill_id: UUID) -> PinFailure | None:
        found = self.skills.get(skill_id)
        if found is None or (found[1].is_user and found[0] != user_id):
            return PinFailure(PinFailureCode.NOT_FOUND, skill_id)
        if skill_id in self.disabled:
            return PinFailure(PinFailureCode.DISABLED, skill_id)
        if skill_id in self.unready:
            return PinFailure(PinFailureCode.NOT_READY, skill_id)
        return None


@dataclass
class FakeContextData:
    memories: dict[UUID, list[UsedMemoryRow]] = field(default_factory=dict[UUID, list[UsedMemoryRow]])
    sources: dict[UUID, list[UsedSourceRow]] = field(default_factory=dict[UUID, list[UsedSourceRow]])
    skills: dict[UUID, list[UsedSkillRow]] = field(default_factory=dict[UUID, list[UsedSkillRow]])
    citations: dict[UUID, CitationRow] = field(default_factory=dict[UUID, CitationRow])
    searched: set[UUID] = field(default_factory=set[UUID])
    chunks: dict[UUID, set[UUID]] = field(default_factory=dict[UUID, set[UUID]])
    source_chunks: dict[tuple[UUID, UUID], set[UUID]] = field(default_factory=dict[tuple[UUID, UUID], set[UUID]])
    owners_asked: list[tuple[str, UUID, UUID]] = field(default_factory=list[tuple[str, UUID, UUID]])

    def factory(self, session: AsyncSession) -> "FakeContextStore":
        del session
        return FakeContextStore(self)


class FakeContextStore:
    def __init__(self, data: FakeContextData) -> None:
        self._data = data

    async def used_memories(self, user_id: UUID, job_id: UUID) -> list[UsedMemoryRow]:
        del user_id
        return list(self._data.memories.get(job_id, []))

    async def used_sources(self, user_id: UUID, job_id: UUID) -> list[UsedSourceRow]:
        self._data.owners_asked.append(("sources", user_id, job_id))
        return list(self._data.sources.get(job_id, []))

    async def used_skills(self, user_id: UUID, job_id: UUID) -> list[UsedSkillRow]:
        self._data.owners_asked.append(("skills", user_id, job_id))
        return list(self._data.skills.get(job_id, []))

    async def citations(self, user_id: UUID, chunk_ids: Collection[UUID]) -> dict[UUID, CitationRow]:
        del user_id
        return {chunk_id: self._data.citations[chunk_id] for chunk_id in chunk_ids if chunk_id in self._data.citations}

    async def web_searched(self, job_id: UUID) -> bool:
        return job_id in self._data.searched

    async def retrieved_chunk_ids(self, job_id: UUID) -> set[UUID]:
        return set(self._data.chunks.get(job_id, set()))

    async def source_chunk_ids(
        self, user_id: UUID, source_ids: Collection[UUID], chunk_ids: Collection[UUID]
    ) -> set[UUID]:
        self._data.owners_asked.append(("source_chunks", user_id, user_id))
        owned = self._data.source_chunks
        allowed = {chunk for source_id in source_ids for chunk in owned.get((user_id, source_id), set[UUID]())}
        return {chunk_id for chunk_id in chunk_ids if chunk_id in allowed}


@dataclass
class FakeFeedbackData:
    rows: dict[tuple[UUID, UUID], JobFeedback] = field(default_factory=dict[tuple[UUID, UUID], JobFeedback])

    def factory(self, session: AsyncSession) -> "FakeFeedbackStore":
        del session
        return FakeFeedbackStore(self)


class FakeFeedbackStore:
    def __init__(self, data: FakeFeedbackData) -> None:
        self._data = data

    async def get(self, user_id: UUID, job_id: UUID) -> JobFeedback | None:
        return self._data.rows.get((user_id, job_id))

    async def upsert(self, row: NewFeedback) -> JobFeedback:
        key = (row.user_id, row.job_id)
        now = datetime.now(UTC)
        existing = self._data.rows.get(key)
        saved = JobFeedback(
            id=existing.id if existing else new_id(),
            job_id=row.job_id,
            user_id=row.user_id,
            rating=row.rating,
            tags=list(row.tags),
            comment=row.comment,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        self._data.rows[key] = saved
        return saved

    async def all_of(self, user_id: UUID) -> list[JobFeedback]:
        return [row for (owner, _), row in self._data.rows.items() if owner == user_id]

    async def delete_all(self, user_id: UUID) -> int:
        keys = [key for key in self._data.rows if key[0] == user_id]
        for key in keys:
            del self._data.rows[key]
        return len(keys)
