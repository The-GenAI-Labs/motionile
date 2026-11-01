from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final
from uuid import UUID

import structlog

from motionile.engine.ai.ports import (
    ContextContribution,
    ContextProvider,
    ContextSection,
    ContributionKind,
    JobSnapshot,
    SourceUse,
)
from motionile.engine.ai.references.ports import IsolationViolationError

MAX_CONTEXT_CHARS: Final = 6_000
MAX_SECTION_CHARS: Final = 1_500
TOPIC_SECTION_TITLE: Final = "topic"
PREFERENCES_SECTION_TITLE: Final = "preferences"
MEMORY_KIND: Final = "memory"
KNOWLEDGE_KIND: Final = "knowledge"
WEB_KIND: Final = "web"

logger = structlog.get_logger(__name__)


class TopicContextProvider:
    name = TOPIC_SECTION_TITLE

    async def gather(self, job: JobSnapshot) -> ContextSection | None:
        topic = job.topic
        if topic is None:
            return None
        lines = [f"title: {topic.title}", f"category: {topic.category}", f"subcategory: {topic.subcategory}"]
        if topic.description:
            lines.append(f"description: {topic.description}")
        return ContextSection(title=TOPIC_SECTION_TITLE, text="\n".join(lines))


class PreferencesContextProvider:
    name = PREFERENCES_SECTION_TITLE

    async def gather(self, job: JobSnapshot) -> ContextSection | None:
        preferences = job.preferences
        pairs = (("pace", preferences.pace), ("depth", preferences.depth), ("language", preferences.language))
        lines = [f"{key}: {value}" for key, value in pairs if value]
        if not lines:
            return None
        return ContextSection(title=PREFERENCES_SECTION_TITLE, text="\n".join(lines))


def builtin_providers() -> tuple[ContextProvider, ...]:
    return (TopicContextProvider(), PreferencesContextProvider())


async def gather_sections(providers: Sequence[ContextProvider], job: JobSnapshot) -> list[ContextSection]:
    sections: list[ContextSection] = []
    for provider in providers:
        try:
            section = await provider.gather(job)
        except IsolationViolationError:
            logger.error("ai.context_isolation_violation", provider=provider.name, job_id=str(job.id))
            raise
        except Exception:
            logger.warning("ai.context_provider_failed", provider=provider.name, job_id=str(job.id))
            continue
        if section is not None:
            sections.append(section)
    return sections


def render_sections(sections: Sequence[ContextSection]) -> str:
    rendered = [
        f"{section.title}:\n{section.text[:MAX_SECTION_CHARS]}"
        for section in sections
        if section.text.strip() and not section.reference
    ]
    return "\n".join(rendered)[:MAX_CONTEXT_CHARS]


@dataclass(frozen=True, slots=True)
class ReferenceMaterial:
    memory_block: str = ""
    document_blocks: str = ""
    memory_ids: tuple[UUID, ...] = ()
    chunk_ids: tuple[UUID, ...] = ()
    sources: tuple[SourceUse, ...] = ()
    contributions: tuple[ContextContribution, ...] = ()

    @property
    def blocks(self) -> list[str]:
        return [block for block in (self.memory_block, self.document_blocks) if block]

    def contribution(self, kind: ContributionKind) -> ContextContribution | None:
        return next((item for item in self.contributions if item.kind == kind), None)


def collect_sources(contributions: Sequence[ContextContribution]) -> tuple[SourceUse, ...]:
    unique: dict[UUID | None, SourceUse] = {}
    for kind in (KNOWLEDGE_KIND, WEB_KIND):
        for item in (item for item in contributions if item.kind == kind):
            for source in item.sources:
                unique.setdefault(source.source_id, source)
    return tuple(replace(source, position=position) for position, source in enumerate(unique.values()))


def collect_reference(sections: Sequence[ContextSection]) -> ReferenceMaterial:
    contributions = tuple(section.contribution for section in sections if section.contribution is not None)
    memory = next((section for section in sections if section.reference and section.title == MEMORY_KIND), None)
    documents = [section.text for section in sections if section.reference and section.title != MEMORY_KIND]
    return ReferenceMaterial(
        memory_block=memory.text if memory is not None else "",
        document_blocks="\n".join(documents),
        memory_ids=tuple(memory_id for item in contributions for memory_id in item.memory_ids),
        chunk_ids=tuple(chunk_id for item in contributions for chunk_id in item.chunk_ids),
        sources=collect_sources(contributions),
        contributions=contributions,
    )
