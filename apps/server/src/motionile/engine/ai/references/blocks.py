from collections.abc import Iterable, Sequence
from typing import Final
from uuid import UUID

from motionile.engine.ai.memory.models import RecalledMemories
from motionile.engine.ai.ports import JobSnapshot, SourceUse
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.references.ports import RetrievedPassage, RetrievedPassages

MAX_QUERY_CHARACTERS: Final = 400
FLAGGED_VALUE: Final = "true"
BLOCK_OVERHEAD_TOKENS: Final = 24


def reference_query(job: JobSnapshot) -> str:
    base = job.query or (job.topic.title if job.topic is not None else "")
    return " ".join(base.split())[:MAX_QUERY_CHARACTERS]


def topic_title(job: JobSnapshot) -> str | None:
    return job.topic.title if job.topic is not None else None


def memory_block(memories: RecalledMemories, boundary: DataBoundary | None = None) -> str:
    return delimit(
        "user_memory", "\n".join(f"- {item.kind}: {item.content}" for item in memories.items), boundary=boundary
    )


def document_attributes(passage: RetrievedPassage) -> dict[str, str]:
    attributes = {"id": str(passage.chunk_id), "source": passage.source_title}
    if passage.heading:
        attributes["heading"] = passage.heading
    if passage.flagged:
        attributes["flagged"] = FLAGGED_VALUE
    return attributes


def document_block(passage: RetrievedPassage, boundary: DataBoundary | None = None) -> str:
    return delimit("reference_document", passage.text, boundary=boundary, attributes=document_attributes(passage))


def document_blocks(passages: Iterable[RetrievedPassage], boundary: DataBoundary | None = None) -> list[str]:
    return [document_block(passage, boundary) for passage in passages]


def within_budget(passages: RetrievedPassages, token_budget: int, limit: int) -> tuple[RetrievedPassage, ...]:
    kept: list[RetrievedPassage] = []
    remaining = token_budget
    for passage in passages.items:
        cost = passage.token_count + BLOCK_OVERHEAD_TOKENS
        if len(kept) >= limit or cost > remaining:
            continue
        remaining -= cost
        kept.append(passage)
    return tuple(kept)


def source_uses(passages: Sequence[RetrievedPassage]) -> tuple[SourceUse, ...]:
    seen: dict[UUID, RetrievedPassage] = {}
    for passage in passages:
        seen.setdefault(passage.source_id, passage)
    return tuple(
        SourceUse(
            source_id=passage.source_id,
            kind=passage.source_kind,
            title=passage.source_title,
            uri=passage.source_uri,
            position=position,
        )
        for position, passage in enumerate(seen.values())
    )
