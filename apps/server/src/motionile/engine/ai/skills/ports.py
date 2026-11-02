from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from motionile.engine.ai.ports import LoadedSkill, SkillLayer, SkillSummary


class SkillCandidate(Protocol):
    @property
    def skill_id(self) -> UUID: ...

    @property
    def summary(self) -> SkillSummary: ...


@dataclass(frozen=True, slots=True)
class PinnedSkill:
    skill_id: UUID
    is_user: bool
    summary: SkillSummary


class UserSkillCatalog(Protocol):
    async def candidates(
        self, user_id: UUID, layer: SkillLayer, embedding: Sequence[float], limit: int
    ) -> Sequence[SkillCandidate]: ...

    async def load(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadedSkill]: ...


class PinnedSkills(Protocol):
    async def resolve(self, user_id: UUID, skill_ids: Sequence[UUID]) -> Sequence[PinnedSkill]: ...
