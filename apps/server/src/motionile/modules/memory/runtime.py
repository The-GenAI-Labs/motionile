from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.modules.platform import PlatformService

MAX_PER_USER_KEY = "memory.max_per_user"
MAX_LENGTH_KEY = "memory.max_length"
RECALL_BUDGET_SETTING = "memory.recall_token_budget"
RECALL_LIMIT_KEY = "memory.recall_limit"
DEDUP_SIMILARITY_KEY = "memory.dedup_similarity_milli"
PROPOSALS_PER_JOB_KEY = "memory.proposals_per_job"


@dataclass(frozen=True, slots=True)
class MemoryLimits:
    max_per_user: int
    max_length: int
    recall_token_budget: int
    recall_limit: int
    dedup_similarity_milli: int
    proposals_per_job: int


class RuntimeSettings(Protocol):
    async def limits(self, session: AsyncSession) -> MemoryLimits: ...


class PlatformRuntimeSettings:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def limits(self, session: AsyncSession) -> MemoryLimits:
        platform = PlatformService(session, self._redis)
        return MemoryLimits(
            max_per_user=await self._integer(platform, MAX_PER_USER_KEY),
            max_length=await self._integer(platform, MAX_LENGTH_KEY),
            recall_token_budget=await self._integer(platform, RECALL_BUDGET_SETTING),
            recall_limit=await self._integer(platform, RECALL_LIMIT_KEY),
            dedup_similarity_milli=await self._integer(platform, DEDUP_SIMILARITY_KEY),
            proposals_per_job=await self._integer(platform, PROPOSALS_PER_JOB_KEY),
        )

    @staticmethod
    async def _integer(platform: PlatformService, key: str) -> int:
        value = await platform.setting_value(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"setting {key} is not an integer")
        return value
