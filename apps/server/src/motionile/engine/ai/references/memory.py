from dataclasses import dataclass
from typing import Final

from motionile.engine.ai.memory.models import RecalledMemories, RecalledMemory
from motionile.engine.ai.ports import ContextContribution, ContextSection, JobSnapshot
from motionile.engine.ai.references.blocks import memory_block, reference_query, topic_title
from motionile.engine.ai.references.ports import MemoryRecall

MEMORY_SECTION_TITLE: Final = "memory"


@dataclass(frozen=True, slots=True)
class MemoryContextConfig:
    token_budget: int = 600
    limit: int = 8


def within_limits(recalled: RecalledMemories, config: MemoryContextConfig) -> RecalledMemories:
    kept: list[RecalledMemory] = []
    remaining = config.token_budget
    for item in recalled.items:
        if len(kept) >= config.limit or item.token_count > remaining:
            continue
        remaining -= item.token_count
        kept.append(item)
    return RecalledMemories.of(kept)


class MemoryContextProvider:
    name = MEMORY_SECTION_TITLE

    def __init__(self, recall: MemoryRecall, config: MemoryContextConfig | None = None) -> None:
        self._recall = recall
        self._config = config or MemoryContextConfig()

    async def gather(self, job: JobSnapshot) -> ContextSection | None:
        if not job.preferences.memory_enabled:
            return None
        recalled = await self._recall.recall(
            job,
            query=reference_query(job),
            topic=topic_title(job),
            token_budget=self._config.token_budget,
            limit=self._config.limit,
        )
        memories = within_limits(recalled, self._config)
        if not memories.items:
            return None
        contribution = ContextContribution(
            kind="memory", count=len(memories.items), tokens=memories.total_tokens, memory_ids=memories.ids
        )
        return ContextSection(
            title=MEMORY_SECTION_TITLE, text=memory_block(memories), reference=True, contribution=contribution
        )
