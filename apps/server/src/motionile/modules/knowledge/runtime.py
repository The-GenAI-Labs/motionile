from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.redis import RedisStore
from motionile.modules.knowledge.domain import KnowledgeLimits, RetrievalLimits
from motionile.modules.platform import PlatformService, SettingValue


def as_integer(key: str, value: SettingValue) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"setting {key} is not an integer")
    return value


def as_boolean(key: str, value: SettingValue) -> bool:
    if not isinstance(value, bool):
        raise TypeError(f"setting {key} is not a boolean")
    return value


class PlatformRuntimeSettings:
    def __init__(self, redis: RedisStore) -> None:
        self._redis = redis

    async def limits(self, session: AsyncSession) -> KnowledgeLimits:
        return KnowledgeLimits(
            max_sources_per_user=await self._integer(session, "knowledge.max_sources_per_user"),
            max_chunks_per_user=await self._integer(session, "knowledge.max_chunks_per_user"),
            max_upload_bytes=await self._integer(session, "knowledge.max_upload_bytes"),
            max_pages=await self._integer(session, "knowledge.max_pages"),
            max_characters=await self._integer(session, "knowledge.max_characters"),
            url_timeout_seconds=await self._integer(session, "knowledge.url_timeout_seconds"),
            url_max_bytes=await self._integer(session, "knowledge.url_max_bytes"),
            domain_rate_limit_per_minute=await self._integer(session, "knowledge.domain_rate_limit_per_minute"),
        )

    async def retrieval(self, session: AsyncSession) -> RetrievalLimits:
        key = "rag.rerank_enabled"
        return RetrievalLimits(
            token_budget=await self._integer(session, "rag.token_budget"),
            top_k=await self._integer(session, "rag.top_k"),
            rerank_enabled=as_boolean(key, await self._value(session, key)),
        )

    async def web_retention_days(self, session: AsyncSession) -> int:
        return await self._integer(session, "search.web_retention_days")

    async def max_web_results(self, session: AsyncSession) -> int:
        return await self._integer(session, "search.max_results")

    async def _value(self, session: AsyncSession, key: str) -> SettingValue:
        return await PlatformService(session, self._redis).setting_value(key)

    async def _integer(self, session: AsyncSession, key: str) -> int:
        return as_integer(key, await self._value(session, key))
