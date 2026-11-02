from dataclasses import dataclass
from typing import Final

from motionile.engine.ai.llm.models import CallContext, Embedder
from motionile.engine.ai.ports import ContextContribution, ContextSection, JobSnapshot
from motionile.engine.ai.references.blocks import (
    document_blocks,
    reference_query,
    source_uses,
    within_budget,
)
from motionile.engine.ai.references.ports import IsolationViolationError, KnowledgeRetriever, RetrievedPassages

KNOWLEDGE_SECTION_TITLE: Final = "knowledge"
CONTEXT_STAGE: Final = "context"
LIBRARY_KINDS: Final = frozenset({"url", "document"})


@dataclass(frozen=True, slots=True)
class KnowledgeContextConfig:
    token_budget: int = 3000
    top_k: int = 8
    rerank: bool = False


def retrieval_context(job: JobSnapshot) -> CallContext:
    return CallContext(
        user_id=job.user_id, job_id=job.id, stage=CONTEXT_STAGE, call_key=f"{job.id}:{CONTEXT_STAGE}:retrieve"
    )


def web_may_apply(job: JobSnapshot) -> bool:
    mode = job.options.web_search or job.preferences.web_search_default
    return mode != "off"


def ensure_in_scope(job: JobSnapshot, passages: RetrievedPassages) -> None:
    attached = set(job.options.source_ids)
    for passage in passages.items:
        if passage.source_kind in LIBRARY_KINDS and passage.source_id not in attached:
            raise IsolationViolationError


class KnowledgeContextProvider:
    name = KNOWLEDGE_SECTION_TITLE

    def __init__(
        self, retriever: KnowledgeRetriever, embedder: Embedder, config: KnowledgeContextConfig | None = None
    ) -> None:
        self._retriever = retriever
        self._embedder = embedder
        self._config = config or KnowledgeContextConfig()

    async def gather(self, job: JobSnapshot) -> ContextSection | None:
        if not job.options.source_ids and not web_may_apply(job):
            return None
        query = reference_query(job)
        if not query:
            return None
        (embedding,) = await self._embedder.embed([query], retrieval_context(job))
        retrieved = await self._retriever.retrieve(
            job,
            query=query,
            embedding=embedding,
            token_budget=self._config.token_budget,
            top_k=self._config.top_k,
            rerank=self._config.rerank,
        )
        ensure_in_scope(job, retrieved)
        kept = within_budget(retrieved, self._config.token_budget, self._config.top_k)
        if not kept:
            return None
        contribution = ContextContribution(
            kind="knowledge",
            count=len(kept),
            tokens=sum(passage.token_count for passage in kept),
            chunk_ids=tuple(passage.chunk_id for passage in kept),
            sources=source_uses(kept),
        )
        return ContextSection(
            title=KNOWLEDGE_SECTION_TITLE,
            text="\n".join(document_blocks(kept)),
            reference=True,
            contribution=contribution,
        )
