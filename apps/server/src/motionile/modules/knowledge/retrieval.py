import re
from collections.abc import Awaitable, Callable, Collection, Sequence
from typing import Final
from uuid import UUID

import structlog

from motionile.engine.ai.rag import PackLimits, apply_rerank, fuse_with_demotion, pack_to_budget
from motionile.modules.knowledge.models import EMBEDDING_DIMENSIONS
from motionile.modules.knowledge.ports import RerankCandidate, Reranker, RetrievedPassage
from motionile.modules.knowledge.search_repository import SearchStore

logger = structlog.get_logger(__name__)

type ExclusionLookup = Callable[[Collection[UUID]], Awaitable[frozenset[UUID]]]

CANDIDATE_MULTIPLIER: Final = 4
MIN_CANDIDATES: Final = 24
MAX_CANDIDATES: Final = 100
MAX_RERANK_CANDIDATES: Final = 30
MIN_KEYWORD_LENGTH: Final = 3
MAX_KEYWORDS: Final = 24
WORD: Final = re.compile(r"\w+", re.UNICODE)
STOPWORDS: Final = frozenset(
    {
        "a",
        "about",
        "above",
        "after",
        "again",
        "all",
        "also",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "him",
        "his",
        "how",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "me",
        "more",
        "most",
        "my",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "out",
        "over",
        "own",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "explain",
        "tell",
        "give",
        "describe",
    }
)


def keyword_query(text: str) -> str:
    words = dict.fromkeys(WORD.findall(text.lower()))
    kept = [word for word in words if len(word) >= MIN_KEYWORD_LENGTH and word not in STOPWORDS]
    return " ".join(kept[:MAX_KEYWORDS])


def candidate_count(top_k: int) -> int:
    return min(max(top_k * CANDIDATE_MULTIPLIER, MIN_CANDIDATES), MAX_CANDIDATES)


def clean_first(passages: Sequence[RetrievedPassage]) -> list[RetrievedPassage]:
    return [*(item for item in passages if not item.flagged), *(item for item in passages if item.flagged)]


async def reranked(query: str, passages: list[RetrievedPassage], rerank: Reranker) -> list[RetrievedPassage]:
    head = passages[:MAX_RERANK_CANDIDATES]
    tail = passages[MAX_RERANK_CANDIDATES:]
    candidates = [RerankCandidate(item.chunk_id, item.heading, item.text) for item in head]
    try:
        order = await rerank(query, candidates)
    except Exception as error:
        logger.warning("knowledge.rerank_failed", error=type(error).__name__)
        return passages
    return [*clean_first(apply_rerank(head, list(order), key=lambda item: item.chunk_id)), *tail]


async def retrieve(  # noqa: PLR0913
    store: SearchStore,
    *,
    user_id: UUID,
    source_ids: Collection[UUID],
    job_id: UUID | None,
    query_text: str,
    query_embedding: Sequence[float],
    token_budget: int,
    top_k: int,
    rerank: Reranker | None,
    excluded: ExclusionLookup | None = None,
) -> list[RetrievedPassage]:
    if token_budget < 1 or top_k < 1:
        raise ValueError("token_budget and top_k must be positive")
    if len(query_embedding) != EMBEDDING_DIMENSIONS:
        raise ValueError("query_embedding has the wrong number of dimensions")
    eligible = await store.eligible_source_ids(user_id, source_ids, job_id)
    if not eligible:
        return []
    limit = candidate_count(top_k)
    by_vector = await store.vector_ranking(user_id, eligible, query_embedding, limit)
    keywords = keyword_query(query_text)
    by_text = await store.text_ranking(user_id, eligible, keywords, limit) if keywords else []
    flagged = {ranked.chunk_id for ranked in (*by_vector, *by_text) if ranked.flagged}
    fused = fuse_with_demotion(
        [[ranked.chunk_id for ranked in by_vector], [ranked.chunk_id for ranked in by_text]], flagged
    )
    wanted = [item.key for item in fused[:limit]]
    found = await store.passages(user_id, wanted)
    hidden = await excluded(list(found)) if excluded is not None and found else frozenset[UUID]()
    ordered = [found[chunk_id] for chunk_id in wanted if chunk_id in found and chunk_id not in hidden]
    if rerank is not None and len(ordered) > 1:
        ordered = await reranked(query_text, ordered, rerank)
    return pack_to_budget(ordered, token_count=lambda item: item.token_count, limits=PackLimits(token_budget, top_k))
