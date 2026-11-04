from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.skills.models import Skill, SkillVersion


@dataclass(frozen=True, slots=True)
class SummaryCandidate:
    version_id: UUID
    slug: str
    name: str
    description: str
    body_md: str


@dataclass(frozen=True, slots=True)
class SummaryRecord:
    skill_id: UUID
    slug: str
    version_id: UUID
    version: int
    summary_md: str | None
    reviewed_at: datetime | None
    reviewed_by: UUID | None


class SqlSummaryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def missing(self, limit: int) -> list[SummaryCandidate]:
        statement = (
            select(SkillVersion.id, Skill.slug, Skill.name, Skill.description, SkillVersion.body_md)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(Skill.visibility == "system", Skill.deleted_at.is_(None), SkillVersion.public_summary_md.is_(None))
            .order_by(Skill.slug, SkillVersion.version)
            .limit(limit)
        )
        rows = await self.session.execute(statement)
        return [SummaryCandidate(*row) for row in rows.tuples()]

    async def store_generated(self, version_id: UUID, summary_md: str) -> bool:
        statement = (
            update(SkillVersion)
            .where(SkillVersion.id == version_id, SkillVersion.public_summary_md.is_(None))
            .values(public_summary_md=summary_md, updated_at=func.now())
            .returning(SkillVersion.id)
        )
        return (await self.session.scalar(statement)) is not None

    async def record(self, slug: str, version_id: UUID) -> SummaryRecord | None:
        statement = (
            select(
                Skill.id,
                Skill.slug,
                SkillVersion.id,
                SkillVersion.version,
                SkillVersion.public_summary_md,
                SkillVersion.public_summary_reviewed_at,
                SkillVersion.public_summary_reviewed_by,
            )
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(
                Skill.slug == slug,
                Skill.visibility == "system",
                Skill.deleted_at.is_(None),
                SkillVersion.id == version_id,
            )
        )
        row = (await self.session.execute(statement)).first()
        return SummaryRecord(*row) if row is not None else None

    async def review(self, version_id: UUID, summary_md: str, reviewer: UUID, at: datetime) -> None:
        await self.session.execute(
            update(SkillVersion)
            .where(SkillVersion.id == version_id)
            .values(
                public_summary_md=summary_md,
                public_summary_reviewed_at=at,
                public_summary_reviewed_by=reviewer,
                updated_at=func.now(),
            )
        )
