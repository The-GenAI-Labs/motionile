from datetime import UTC, datetime

import pytest
from tests.fakes.settings import make_settings

from motionile.core.clock import FrozenClock
from motionile.core.config import ProvidersMode, SafetySettings
from motionile.engine.safety.malware import ClamdClient, ClamdVersion
from motionile.modules.safety import tasks as safety_tasks
from motionile.modules.safety.factory import hive_callback_base_url
from motionile.modules.safety.screening import LEGAL_HOLD_NAME, SafetyScreener
from motionile.modules.users import content_screening, purge_registry

NOW = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)


class FixedVersion:
    def __init__(self, version: ClamdVersion | None) -> None:
        self._version = version

    async def version(self) -> ClamdVersion | None:
        return self._version


def test_safety_registers_its_screener_and_legal_hold_with_users() -> None:
    assert content_screening.registered
    assert LEGAL_HOLD_NAME in purge_registry.hold_names()
    assert isinstance(SafetyScreener(), SafetyScreener)


def test_the_hive_callback_lives_under_the_origin_exempt_webhooks_prefix() -> None:
    settings = make_settings()

    url = hive_callback_base_url(settings)

    assert url == settings.auth.api_origin.rstrip("/") + "/v1/webhooks/safety/hive"


async def test_the_signature_age_is_emitted_from_the_clamd_version(monkeypatch: pytest.MonkeyPatch) -> None:
    emitted: list[float] = []
    monkeypatch.setattr(safety_tasks, "emit_malware_signature_age", emitted.append)
    version = ClamdVersion("1.5.4", 28172, datetime(2026, 11, 6, 6, 0, tzinfo=UTC))

    age = await safety_tasks.measure_signature_age(FixedVersion(version), FrozenClock(NOW))

    assert age == pytest.approx(6.0)
    assert emitted == [pytest.approx(6.0)]


async def test_an_unreachable_scanner_reports_unavailability(monkeypatch: pytest.MonkeyPatch) -> None:
    outages: list[tuple[str, str]] = []

    def record(check: str, provider: str) -> None:
        outages.append((check, provider))

    monkeypatch.setattr(safety_tasks, "emit_scanner_unavailable", record)

    assert await safety_tasks.measure_signature_age(FixedVersion(None), FrozenClock(NOW)) is None
    assert outages == [("malware", "clamav")]


async def test_a_version_without_a_database_date_emits_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    emitted: list[float] = []
    monkeypatch.setattr(safety_tasks, "emit_malware_signature_age", emitted.append)

    age = await safety_tasks.measure_signature_age(FixedVersion(ClamdVersion("1.5.4", None, None)), FrozenClock(NOW))

    assert age is None
    assert emitted == []


def test_the_task_only_runs_against_a_configured_scanner() -> None:
    fake = make_settings()
    live = make_settings(providers_mode=ProvidersMode.LIVE).model_copy(
        update={"safety": SafetySettings(clamd_host="clamav")}
    )

    assert safety_tasks.signature_client_for(fake) is None
    client = safety_tasks.signature_client_for(live)
    assert isinstance(client, ClamdClient)
    assert (client.host, client.port) == ("clamav", 3310)
    assert safety_tasks.report_malware_signature_age.name.removeprefix("motionile:") == "safety.malware_signature_age"
