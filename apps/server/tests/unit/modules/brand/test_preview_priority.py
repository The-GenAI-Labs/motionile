from typing import Any
from uuid import UUID

import pytest
from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.brand import tasks as brand_tasks
from motionile.modules.media import tasks as media_tasks

USER = UUID(int=1)
PROFILE = UUID(int=2)
PREVIEW = UUID(int=3)


class ConfiguredTask:
    def __init__(self, *, already_queued: bool = False) -> None:
        self.already_queued = already_queued
        self.configuration: dict[str, Any] = {}
        self.deferred: dict[str, Any] = {}

    def configure(self, **configuration: Any) -> "ConfiguredTask":
        self.configuration = configuration
        return self

    async def defer_async(self, **arguments: Any) -> None:
        if self.already_queued:
            raise AlreadyEnqueued
        self.deferred = arguments


def render_priority(monkeypatch: pytest.MonkeyPatch) -> int:
    recorded: list[int] = []

    def capture(session: AsyncSession, task: object, *, priority: int = 0, **arguments: object) -> None:
        del session, task, arguments
        recorded.append(priority)

    monkeypatch.setattr(media_tasks, "defer_after_commit", capture)
    media_tasks.dispatch_render(AsyncSession(), UUID(int=4))
    return recorded[0]


async def test_free_brand_previews_queue_below_paid_renders_and_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = ConfiguredTask()
    monkeypatch.setattr(brand_tasks, "render_preview", recorder)

    await brand_tasks.defer_preview(USER, PROFILE, PREVIEW)

    priority = recorder.configuration["priority"]
    assert priority == brand_tasks.PREVIEW_PRIORITY
    assert priority < 0
    assert priority < render_priority(monkeypatch)
    assert priority < media_tasks.CHECK_PRIORITY
    assert recorder.configuration["queueing_lock"] == f"brand.preview:{PREVIEW}"
    assert recorder.deferred == {"user_id": str(USER), "profile_id": str(PROFILE), "preview_id": str(PREVIEW)}


async def test_a_preview_already_queued_is_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(brand_tasks, "render_preview", ConfiguredTask(already_queued=True))

    await brand_tasks.defer_preview(USER, PROFILE, PREVIEW)
