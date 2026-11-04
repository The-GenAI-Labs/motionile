from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Final, Protocol, cast
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.ports import SkillUse, SourceUse
from motionile.modules.credits import UsageRecord
from motionile.modules.generation.models import Job, JobEvent, JobMemory, JobSkill
from motionile.modules.generation.models import JobSource as JobSourceRow
from motionile.modules.generation.repository import FRESH_ROWS
from motionile.modules.knowledge import RagChunk, RagSource, SourceKind, SourceStatus
from motionile.modules.memory import Memory
from motionile.modules.skills import Skill, SkillVersion

SEARCH_STAGE: Final = "search"
CONTEXT_READY: Final = "context.ready"
WEB_SEARCHED_KEY: Final = "webSearched"
CHUNK_IDS_KEY: Final = "chunkIds"
TITLE_LIMIT: Final = 500
URI_LIMIT: Final = 2_048
PINNED: Final = "pinned"
ROUTED: Final = "routed"


@dataclass(frozen=True, slots=True)
class UsedMemoryRow:
    id: UUID
    kind: str
    content: str


@dataclass(frozen=True, slots=True)
class UsedSourceRow:
    title: str
    uri: str | None
    kind: str
    source_id: UUID | None


@dataclass(frozen=True, slots=True)
class UsedSkillRow:
    name: str
    slug: str
    version: int
    layer: str
    selection: str
    is_user: bool


@dataclass(frozen=True, slots=True)
class CitationRow:
    chunk_id: UUID
    source_title: str
    source_uri: str | None
    heading: str | None
    content: str


class JobContextStore(Protocol):
    async def used_memories(self, user_id: UUID, job_id: UUID) -> list[UsedMemoryRow]: ...

    async def used_sources(self, user_id: UUID, job_id: UUID) -> list[UsedSourceRow]: ...

    async def used_skills(self, user_id: UUID, job_id: UUID) -> list[UsedSkillRow]: ...

    async def citations(self, user_id: UUID, chunk_ids: Collection[UUID]) -> dict[UUID, CitationRow]: ...

    async def web_searched(self, job_id: UUID) -> bool: ...

    async def retrieved_chunk_ids(self, job_id: UUID) -> set[UUID]: ...

    async def source_chunk_ids(
        self, user_id: UUID, source_ids: Collection[UUID], chunk_ids: Collection[UUID]
    ) -> set[UUID]: ...


class SqlJobContextRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def used_memories(self, user_id: UUID, job_id: UUID) -> list[UsedMemoryRow]:
        statement = (
            select(Memory.id, Memory.kind, Memory.content)
            .join(JobMemory, JobMemory.memory_id == Memory.id)
            .join(Job, Job.id == JobMemory.job_id)
            .where(JobMemory.job_id == job_id, Memory.user_id == user_id, Job.user_id == user_id)
            .order_by(JobMemory.created_at, Memory.id)
        )
        return [UsedMemoryRow(row.id, row.kind, row.content) for row in await self.session.execute(statement)]

    async def used_sources(self, user_id: UUID, job_id: UUID) -> list[UsedSourceRow]:
        statement = (
            select(JobSourceRow)
            .join(Job, Job.id == JobSourceRow.job_id)
            .where(JobSourceRow.job_id == job_id, Job.user_id == user_id)
            .order_by(JobSourceRow.position)
        )
        rows = await self.session.scalars(statement.execution_options(**FRESH_ROWS))
        return [UsedSourceRow(row.title, row.uri, row.kind, row.source_id) for row in rows]

    async def used_skills(self, user_id: UUID, job_id: UUID) -> list[UsedSkillRow]:
        statement = (
            select(
                Skill.name,
                Skill.slug,
                SkillVersion.version,
                SkillVersion.layer,
                JobSkill.selection,
                Skill.owner_user_id,
            )
            .join(SkillVersion, SkillVersion.id == JobSkill.skill_version_id)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .join(Job, Job.id == JobSkill.job_id)
            .where(JobSkill.job_id == job_id, Job.user_id == user_id)
            .order_by((JobSkill.selection == PINNED).desc(), SkillVersion.layer, Skill.slug)
        )
        return [
            UsedSkillRow(row.name, row.slug, row.version, row.layer, row.selection, row.owner_user_id is not None)
            for row in await self.session.execute(statement)
        ]

    async def citations(self, user_id: UUID, chunk_ids: Collection[UUID]) -> dict[UUID, CitationRow]:
        if not chunk_ids:
            return {}
        statement = (
            select(RagChunk.id, RagChunk.heading, RagChunk.content, RagSource.title, RagSource.uri)
            .join(RagSource, RagSource.id == RagChunk.source_id)
            .where(
                RagChunk.id.in_(list(chunk_ids)),
                RagChunk.user_id == user_id,
                RagSource.user_id == user_id,
                RagChunk.flagged.is_(False),
            )
        )
        return {
            row.id: CitationRow(row.id, row.title or row.uri or "Source", row.uri, row.heading, row.content)
            for row in await self.session.execute(statement)
        }

    async def web_searched(self, job_id: UUID) -> bool:
        statement = (
            select(func.jsonb_extract_path_text(JobEvent.payload, WEB_SEARCHED_KEY))
            .where(JobEvent.job_id == job_id, JobEvent.type == CONTEXT_READY)
            .order_by(JobEvent.id.desc())
            .limit(1)
        )
        return await self.session.scalar(statement) == "true"

    async def retrieved_chunk_ids(self, job_id: UUID) -> set[UUID]:
        statement = select(JobEvent.payload).where(JobEvent.job_id == job_id, JobEvent.type == CONTEXT_READY)
        found: set[UUID] = set()
        for payload in await self.session.scalars(statement):
            listed: object = payload.get(CHUNK_IDS_KEY)
            if isinstance(listed, list):
                found.update(UUID(item) for item in cast("list[object]", listed) if isinstance(item, str))
        return found

    async def source_chunk_ids(
        self, user_id: UUID, source_ids: Collection[UUID], chunk_ids: Collection[UUID]
    ) -> set[UUID]:
        if not source_ids or not chunk_ids:
            return set()
        statement = (
            select(RagChunk.id)
            .join(RagSource, RagSource.id == RagChunk.source_id)
            .where(
                RagChunk.id.in_(list(chunk_ids)),
                RagChunk.source_id.in_(list(source_ids)),
                RagChunk.user_id == user_id,
                RagSource.user_id == user_id,
                RagSource.status == SourceStatus.READY.value,
                RagChunk.flagged.is_(False),
            )
        )
        return set(await self.session.scalars(statement))


@dataclass(frozen=True, slots=True)
class WebSourceRow:
    id: UUID
    title: str
    uri: str


@dataclass(frozen=True, slots=True)
class SourceScope:
    kind: str
    job_id: UUID | None


class WebSearchStore(Protocol):
    async def ready_web_sources(self, user_id: UUID, job_id: UUID) -> list[WebSourceRow]: ...

    async def searches_paid(self, job_id: UUID) -> int: ...

    async def source_scopes(self, user_id: UUID, source_ids: Collection[UUID]) -> dict[UUID, SourceScope]: ...


class SqlWebSearchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def ready_web_sources(self, user_id: UUID, job_id: UUID) -> list[WebSourceRow]:
        statement = (
            select(RagSource.id, RagSource.title, RagSource.uri)
            .where(
                RagSource.user_id == user_id,
                RagSource.job_id == job_id,
                RagSource.kind == SourceKind.WEB.value,
                RagSource.status == SourceStatus.READY.value,
            )
            .order_by(RagSource.created_at, RagSource.id)
        )
        return [
            WebSourceRow(row.id, row.title or row.uri or "Source", row.uri or "")
            for row in await self.session.execute(statement)
            if row.uri
        ]

    async def searches_paid(self, job_id: UUID) -> int:
        statement = (
            select(func.count())
            .select_from(UsageRecord)
            .where(UsageRecord.job_id == job_id, UsageRecord.stage == SEARCH_STAGE)
        )
        return int(await self.session.scalar(statement) or 0)

    async def source_scopes(self, user_id: UUID, source_ids: Collection[UUID]) -> dict[UUID, SourceScope]:
        if not source_ids:
            return {}
        statement = select(RagSource.id, RagSource.kind, RagSource.job_id).where(
            RagSource.id.in_(list(source_ids)), RagSource.user_id == user_id
        )
        return {row.id: SourceScope(row.kind, row.job_id) for row in await self.session.execute(statement)}


def clipped(value: str | None, limit: int) -> str | None:
    return value[:limit] if value is not None else None


class SqlJobContextWriter:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def replace(
        self, job_id: UUID, memories: Sequence[UUID], sources: Sequence[SourceUse], skills: Sequence[SkillUse]
    ) -> bool:
        owner = await self.session.scalar(select(Job.user_id).where(Job.id == job_id))
        if owner is None:
            return False
        for table in (JobMemory, JobSourceRow, JobSkill):
            await self.session.execute(delete(table).where(table.job_id == job_id))
        await self.session.flush()
        await self._memories(job_id, owner, memories)
        await self._sources(job_id, owner, sources)
        await self._skills(job_id, skills)
        await self.session.flush()
        return True

    async def _memories(self, job_id: UUID, owner: UUID, memories: Sequence[UUID]) -> None:
        if not memories:
            return
        statement = select(Memory.id).where(Memory.id.in_(list(memories)), Memory.user_id == owner)
        existing = set(await self.session.scalars(statement))
        self.session.add_all(
            JobMemory(job_id=job_id, memory_id=memory_id)
            for memory_id in dict.fromkeys(memories)
            if memory_id in existing
        )

    async def _sources(self, job_id: UUID, owner: UUID, sources: Sequence[SourceUse]) -> None:
        wanted = [source.source_id for source in sources if source.source_id is not None]
        statement = select(RagSource.id).where(RagSource.id.in_(wanted), RagSource.user_id == owner)
        existing = set(await self.session.scalars(statement)) if wanted else set[UUID]()
        for position, source in enumerate(sources):
            self.session.add(
                JobSourceRow(
                    job_id=job_id,
                    source_id=source.source_id if source.source_id in existing else None,
                    kind=source.kind,
                    title=(source.title or source.uri or "Source")[:TITLE_LIMIT],
                    uri=clipped(source.uri, URI_LIMIT),
                    position=position,
                )
            )

    async def _skills(self, job_id: UUID, skills: Sequence[SkillUse]) -> None:
        if not skills:
            return
        statement = select(SkillVersion.id).where(SkillVersion.id.in_([skill.version_id for skill in skills]))
        existing = set(await self.session.scalars(statement))
        seen: set[UUID] = set()
        for skill in skills:
            if skill.version_id not in existing or skill.version_id in seen:
                continue
            seen.add(skill.version_id)
            self.session.add(
                JobSkill(job_id=job_id, skill_version_id=skill.version_id, selection=PINNED if skill.pinned else ROUTED)
            )
