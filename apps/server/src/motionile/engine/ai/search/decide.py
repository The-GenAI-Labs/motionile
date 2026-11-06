from typing import Final

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.llm.metadata import CallMetadataKey
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmClient, LlmTask
from motionile.engine.ai.llm.trace_policy import WITHHELD_VALUE
from motionile.engine.ai.ports import PromptStore
from motionile.engine.ai.prompts.delimit import DataBoundary, delimit
from motionile.engine.ai.prompts.render import render_active

SEARCH_DECIDE_KEY: Final = "search.decide"
SEARCH_DECIDE_FIXTURE: Final = "search-need"


class SearchNeed(AiModel):
    needs_search: bool


class SearchNeedClassifier:
    def __init__(self, llm: LlmClient, prompts: PromptStore) -> None:
        self._llm = llm
        self._prompts = prompts

    async def needs_search(self, context: CallContext, *, query: str, topic: str | None) -> bool:
        prompt = await self._prompts.active(SEARCH_DECIDE_KEY)
        boundary = DataBoundary.new()
        known = f"topic: {topic}" if topic else ""
        blocks = [delimit("context", known, boundary=boundary), delimit("user_query", query, boundary=boundary)]
        call = LlmCall(
            task=LlmTask.ROUTE,
            context=context,
            system_blocks=[render_active(prompt)],
            user_blocks=blocks,
            metadata={
                CallMetadataKey.FIXTURE.value: SEARCH_DECIDE_FIXTURE,
                CallMetadataKey.TRACE.value: WITHHELD_VALUE,
            },
        )
        return (await self._llm.generate(call, SearchNeed)).output.needs_search
