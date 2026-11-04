from typing import Any

import pytest
from procrastinate import App
from tests.fakes.publishing import PublishingHarness, make_harness

from motionile.core.config import Settings
from motionile.core.tasks.app import registered_task_app
from motionile.modules.platform import SETTINGS
from motionile.modules.platform.registry import validate_setting
from motionile.modules.publishing import Platform
from motionile.modules.publishing import tasks as tasks_module
from motionile.modules.publishing.service import AccountsService, RefreshReport


def schedules_of(app: App) -> dict[str, str]:
    registry: dict[tuple[str, str], Any] = vars(app.periodic_registry)["periodic_tasks"]
    return {entry.task.name: entry.cron for entry in registry.values()}


def queues_of(app: App) -> dict[str, str]:
    registered: dict[str, Any] = vars(app)["tasks"]
    return {name: task.queue for name, task in registered.items()}


def test_the_token_refresh_runs_every_ten_minutes_on_the_publishing_queue() -> None:
    app = registered_task_app()

    assert queues_of(app)["motionile:publishing.refresh_tokens"] == "publishing"
    assert schedules_of(app)["motionile:publishing.refresh_tokens"] == "*/10 * * * *"


async def test_the_refresh_task_runs_the_service_and_closes_the_resources(monkeypatch: pytest.MonkeyPatch) -> None:
    harness: PublishingHarness = make_harness()
    closed: list[bool] = []

    class FakeResources:
        async def aclose(self) -> None:
            closed.append(True)

    async def refresh_due() -> RefreshReport:
        return RefreshReport(refreshed=2, failed=1, expired=0)

    def fake_build(settings: Settings, *, application_name: str) -> FakeResources:
        del settings, application_name
        return FakeResources()

    def fake_service(resources: FakeResources) -> AccountsService:
        del resources
        return harness.service

    monkeypatch.setattr(tasks_module, "build_resources", fake_build)
    monkeypatch.setattr(tasks_module, "get_settings", Settings)
    monkeypatch.setattr(harness.service, "refresh_due_accounts", refresh_due)
    monkeypatch.setattr(tasks_module, "accounts_service_for", fake_service)

    report = await tasks_module.refresh_tokens_once()

    assert report == RefreshReport(refreshed=2, failed=1, expired=0)
    assert closed == [True]


def test_the_runtime_settings_are_registered_with_safe_bounds() -> None:
    for platform in Platform:
        definition = SETTINGS[f"publishing.credits.{platform.value}"]
        assert definition.public is True
        assert validate_setting(definition.key, definition.default) == definition.default
        with pytest.raises(ValueError, match="range"):
            validate_setting(definition.key, -1)
    for key in (
        "publishing.max_attempts",
        "publishing.retry_backoff_seconds",
        "publishing.reconcile_delay_seconds",
        "publishing.scheduler_enabled",
        "publishing.max_schedule_days",
        "publishing.token_refresh_lead_minutes",
    ):
        definition = SETTINGS[key]
        assert definition.public is key.endswith("max_schedule_days")
        assert validate_setting(key, definition.default) == definition.default
    assert SETTINGS["publishing.scheduler_enabled"].default is True
    with pytest.raises(ValueError, match="range"):
        validate_setting("publishing.max_attempts", 0)
