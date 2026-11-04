from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.generation import Job, Scene
from motionile.modules.generation import Storyboard as StoryboardRow


class SceneTimings(Protocol):
    async def durations(self, user_id: UUID, job_id: UUID) -> dict[str, int]: ...


class SqlSceneTimings:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def durations(self, user_id: UUID, job_id: UUID) -> dict[str, int]:
        latest = (
            select(StoryboardRow.id)
            .join(Job, Job.id == StoryboardRow.job_id)
            .where(StoryboardRow.job_id == job_id, Job.user_id == user_id)
            .order_by(StoryboardRow.version.desc())
            .limit(1)
            .scalar_subquery()
        )
        statement = select(Scene.scene_key, Scene.actual_duration_ms).where(
            Scene.storyboard_id == latest, Scene.actual_duration_ms.is_not(None)
        )
        rows = await self._session.execute(statement)
        return {key: duration for key, duration in rows if duration is not None}
