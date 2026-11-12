from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol
from uuid import UUID

import structlog

from motionile.engine.ai.memory import RecalledMemories
from motionile.engine.ai.ports import JobSnapshot, LoadedSkill, SkillLayer
from motionile.engine.ai.references.ports import RetrievedPassage, RetrievedPassages
from motionile.engine.ai.skills.ports import SkillCandidate, UserSkillCatalog
from motionile.engine.safety import SafetyVerdict, SubjectType, TextSubject
from motionile.engine.safety.types import MAX_SUBJECT_TEXT_CHARS

WEB_KIND: Final = "web"

logger = structlog.get_logger(__name__)


class SafetyScreening(Protocol):
    async def check_texts(self, subjects: Sequence[TextSubject]) -> list[SafetyVerdict]: ...

    async def excluded_subjects(self, subject_type: SubjectType, ids: Sequence[UUID]) -> frozenset[UUID]: ...


@dataclass(frozen=True, slots=True)
class ScreenItem:
    subject_type: SubjectType
    subject_id: UUID
    text: str


def passage_subject(passage: RetrievedPassage) -> SubjectType:
    return SubjectType.WEB_RESULT if passage.source_kind == WEB_KIND else SubjectType.KNOWLEDGE_CHUNK


class ReferenceScreen:
    def __init__(self, safety: SafetyScreening) -> None:
        self._safety = safety

    async def excluded(self, items: Sequence[ScreenItem]) -> frozenset[UUID]:
        found: set[UUID] = set()
        for subject_type in dict.fromkeys(item.subject_type for item in items):
            ids = [item.subject_id for item in items if item.subject_type is subject_type]
            found |= await self._safety.excluded_subjects(subject_type, ids)
        return frozenset(found)

    async def allowed(self, items: Sequence[ScreenItem], job: JobSnapshot, *, check: bool) -> frozenset[UUID]:
        if not items:
            return frozenset()
        excluded = await self.excluded(items)
        remaining = [item for item in items if item.subject_id not in excluded]
        if not check or not remaining:
            return frozenset(item.subject_id for item in remaining)
        subjects = [
            TextSubject(
                item.subject_type,
                item.text[:MAX_SUBJECT_TEXT_CHARS],
                job.user_id,
                job_id=job.id,
                subject_id=item.subject_id,
            )
            for item in remaining
        ]
        verdicts = await self._safety.check_texts(subjects)
        allowed = frozenset(
            item.subject_id for item, verdict in zip(remaining, verdicts, strict=True) if verdict.allowed
        )
        dropped = len(items) - len(allowed)
        if dropped:
            logger.info("generation.references_dropped", job_id=str(job.id), dropped=dropped)
        return allowed

    async def passages(self, job: JobSnapshot, found: RetrievedPassages, *, check: bool) -> RetrievedPassages:
        items = [ScreenItem(passage_subject(item), item.chunk_id, item.text) for item in found.items]
        allowed = await self.allowed(items, job, check=check)
        return RetrievedPassages(tuple(item for item in found.items if item.chunk_id in allowed))

    async def memories(self, job: JobSnapshot, recalled: RecalledMemories, *, check: bool) -> RecalledMemories:
        items = [ScreenItem(SubjectType.MEMORY, item.id, item.content) for item in recalled.items]
        allowed = await self.allowed(items, job, check=check)
        return RecalledMemories.of([item for item in recalled.items if item.id in allowed])


class ScreenedUserSkills:
    def __init__(self, inner: UserSkillCatalog, safety: SafetyScreening) -> None:
        self._inner = inner
        self._safety = safety

    async def candidates(
        self, user_id: UUID, layer: SkillLayer, embedding: Sequence[float], limit: int
    ) -> Sequence[SkillCandidate]:
        found = list(await self._inner.candidates(user_id, layer, embedding, limit))
        excluded = await self._safety.excluded_subjects(SubjectType.SKILL, [item.skill_id for item in found])
        return [item for item in found if item.skill_id not in excluded]

    async def load(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadedSkill]:
        loaded = await self._inner.load(user_id, version_ids)
        ids = [skill.summary.skill_id for skill in loaded if skill.summary.skill_id is not None]
        excluded = await self._safety.excluded_subjects(SubjectType.SKILL, ids)
        return [skill for skill in loaded if skill.summary.skill_id not in excluded]
