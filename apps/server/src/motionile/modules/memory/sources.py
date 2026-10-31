from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.ai.memory import UserText


@dataclass(frozen=True, slots=True)
class JobUserTexts:
    user_id: UUID
    items: list[UserText]


type UserTextLoader = Callable[[AsyncSession, UUID], Awaitable[JobUserTexts | None]]


class UserTextSources:
    def __init__(self) -> None:
        self._loaders: dict[str, UserTextLoader] = {}

    def register(self, name: str, loader: UserTextLoader) -> None:
        if name in self._loaders:
            raise ValueError(f"user text source {name!r} already exists")
        self._loaders[name] = loader

    def names(self) -> tuple[str, ...]:
        return tuple(self._loaders)

    async def load(self, session: AsyncSession, job_id: UUID) -> JobUserTexts | None:
        for loader in self._loaders.values():
            loaded = await loader(session, job_id)
            if loaded is not None:
                return loaded
        return None


user_text_sources = UserTextSources()
