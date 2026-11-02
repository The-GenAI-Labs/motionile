from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Final, Protocol

import structlog

from motionile.engine.ai.job_options import WebSearchMode
from motionile.engine.ai.llm.models import CallContext
from motionile.engine.ai.ports import ContextContribution, ContextSection, JobSnapshot, SourceUse
from motionile.engine.ai.references.blocks import reference_query, topic_title
from motionile.engine.ai.references.ports import IsolationViolationError, WebIngestResult, WebSearchGateway
from motionile.engine.ai.search.recency import RecencyDecision, decide_recency_heuristics

logger = structlog.get_logger(__name__)

WEB_SECTION_TITLE: Final = "web"
CONTEXT_STAGE: Final = "context"
DECISION_DISABLED: Final = "disabled"
DECISION_FORCED: Final = "forced"
DECISION_HEURISTIC_YES: Final = "heuristic_yes"
DECISION_HEURISTIC_NO: Final = "heuristic_no"
DECISION_MODEL_YES: Final = "model_yes"
DECISION_MODEL_NO: Final = "model_no"
DECISION_MODEL_UNAVAILABLE: Final = "model_unavailable"
DECISION_SEARCH_FAILED: Final = "search_failed"
DECISION_SEARCH_EMPTY: Final = "search_empty"


class NeedClassifier(Protocol):
    async def needs_search(self, context: CallContext, *, query: str, topic: str | None) -> bool: ...


def utc_today() -> date:
    return datetime.now(UTC).date()


def effective_mode(job: JobSnapshot) -> WebSearchMode:
    return job.options.web_search or job.preferences.web_search_default


def decision_context(job: JobSnapshot) -> CallContext:
    return CallContext(
        user_id=job.user_id, job_id=job.id, stage=CONTEXT_STAGE, call_key=f"{job.id}:{CONTEXT_STAGE}:search-need"
    )


def web_sources(result: WebIngestResult) -> tuple[SourceUse, ...]:
    return tuple(
        SourceUse(source_id=page.source_id, kind="web", title=page.title, uri=page.uri, position=position)
        for position, page in enumerate(result.sources)
    )


def recorded(decision: str, *, searched: bool, sources: tuple[SourceUse, ...] = ()) -> ContextSection:
    contribution = ContextContribution(
        kind="web", count=len(sources), sources=sources, web_searched=searched, web_decision=decision
    )
    return ContextSection(title=WEB_SECTION_TITLE, text="", contribution=contribution)


class WebSearchContextProvider:
    name = WEB_SECTION_TITLE

    def __init__(
        self,
        gateway: WebSearchGateway,
        classifier: NeedClassifier | None = None,
        today: Callable[[], date] = utc_today,
    ) -> None:
        self._gateway = gateway
        self._classifier = classifier
        self._today = today

    async def gather(self, job: JobSnapshot) -> ContextSection | None:
        mode = effective_mode(job)
        if mode == "off":
            return recorded(DECISION_DISABLED, searched=False)
        query = reference_query(job)
        topic = topic_title(job)
        if not query:
            return recorded(DECISION_DISABLED, searched=False)
        wanted, decision = await self._decide(job, mode, query, topic)
        if not wanted:
            return recorded(decision, searched=False)
        try:
            result = await self._gateway.search_and_ingest(job, query=query, topic=topic)
        except IsolationViolationError:
            raise
        except Exception:
            logger.warning("ai.web_search_failed", job_id=str(job.id))
            return recorded(DECISION_SEARCH_FAILED, searched=False)
        if not result.sources:
            return recorded(DECISION_SEARCH_EMPTY, searched=False)
        return recorded(decision, searched=True, sources=web_sources(result))

    async def _decide(self, job: JobSnapshot, mode: WebSearchMode, query: str, topic: str | None) -> tuple[bool, str]:
        if mode == "on":
            return True, DECISION_FORCED
        heuristic = decide_recency_heuristics(query, topic, today=self._today())
        if heuristic is RecencyDecision.YES:
            return True, DECISION_HEURISTIC_YES
        if heuristic is RecencyDecision.NO:
            return False, DECISION_HEURISTIC_NO
        if self._classifier is None:
            return False, DECISION_MODEL_UNAVAILABLE
        try:
            needed = await self._classifier.needs_search(decision_context(job), query=query, topic=topic)
        except Exception:
            logger.warning("ai.web_search_decision_failed", job_id=str(job.id))
            return False, DECISION_MODEL_UNAVAILABLE
        return (True, DECISION_MODEL_YES) if needed else (False, DECISION_MODEL_NO)
