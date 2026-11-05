from motionile.modules.knowledge.dependencies import KnowledgeServiceDep
from motionile.modules.knowledge.domain import FailureCode, SourceKind, SourceStatus
from motionile.modules.knowledge.exceptions import (
    SourceBusyError,
    SourceExistsError,
    SourceLimitReachedError,
    SourceNotFoundError,
    SourceNotReadyError,
    SourceNotRefreshableError,
)
from motionile.modules.knowledge.hooks import register_hooks
from motionile.modules.knowledge.models import EMBEDDING_DIMENSIONS, RagChunk, RagSource
from motionile.modules.knowledge.ports import RerankCandidate, Reranker, RetrievedPassage
from motionile.modules.knowledge.provider import knowledge_service_for
from motionile.modules.knowledge.repository import SourceFilter
from motionile.modules.knowledge.router import knowledge_router
from motionile.modules.knowledge.service import (
    KnowledgeService,
    WebIngestResult,
    WebPage,
    WebSourceRef,
)
from motionile.modules.knowledge.tasks import defer_ingest

register_hooks()


__all__ = [
    "EMBEDDING_DIMENSIONS",
    "FailureCode",
    "KnowledgeService",
    "KnowledgeServiceDep",
    "RagChunk",
    "RagSource",
    "RerankCandidate",
    "Reranker",
    "RetrievedPassage",
    "SourceBusyError",
    "SourceExistsError",
    "SourceFilter",
    "SourceKind",
    "SourceLimitReachedError",
    "SourceNotFoundError",
    "SourceNotReadyError",
    "SourceNotRefreshableError",
    "SourceStatus",
    "WebIngestResult",
    "WebPage",
    "WebSourceRef",
    "defer_ingest",
    "knowledge_router",
    "knowledge_service_for",
]
