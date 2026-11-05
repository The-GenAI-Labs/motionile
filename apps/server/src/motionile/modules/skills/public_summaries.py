from dataclasses import dataclass

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.skills.models import Skill, SkillVersion


@dataclass(frozen=True, slots=True)
class PublicSkillSummary:
    slug: str
    name: str
    description: str
    layer: str
    version: int
    summary_md: str | None


def summary_query() -> Select[str, str, str, str, int, str | None]:
    return (
        select(
            Skill.slug, Skill.name, Skill.description, Skill.layer, SkillVersion.version, SkillVersion.public_summary_md
        )
        .join(SkillVersion, SkillVersion.id == Skill.current_version_id)
        .where(
            Skill.visibility == "system",
            Skill.status == "active",
            Skill.is_enabled.is_(True),
            Skill.deleted_at.is_(None),
        )
    )


class PublicSkillSummaries:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def all(self, layer: str | None = None) -> list[PublicSkillSummary]:
        statement = summary_query().order_by(Skill.layer, Skill.slug)
        if layer is not None:
            statement = statement.where(Skill.layer == layer)
        rows = (await self.session.execute(statement)).all()
        return [PublicSkillSummary(*row) for row in rows]

    async def get(self, slug: str) -> PublicSkillSummary | None:
        row = (await self.session.execute(summary_query().where(Skill.slug == slug))).first()
        return PublicSkillSummary(*row) if row is not None else None
