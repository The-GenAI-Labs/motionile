from collections.abc import Iterator
from typing import Any, cast

import orjson
import pytest

from motionile.core import metrics
from motionile.core.config import AppEnv, AppSettings, ObservabilitySettings, Settings
from motionile.core.metrics import (
    configure_metrics,
    emit_malware_signature_age,
    emit_media_spend,
    emit_safety_check,
    emit_scanner_unavailable,
    emit_signing_certificate_days_left,
)


@pytest.fixture
def lines() -> Iterator[list[dict[str, Any]]]:
    captured: list[dict[str, Any]] = []
    previous = (metrics.emitter.namespace, metrics.emitter.enabled, metrics.emitter.writer, metrics.emitter.clock)
    settings = Settings(app=AppSettings(env=AppEnv.CI), observability=ObservabilitySettings(metrics_emf_enabled=True))
    configure_metrics(settings, writer=lambda line: captured.append(orjson.loads(line)))
    metrics.emitter.clock = lambda: 1_700_000_000.5
    yield captured
    metrics.emitter.namespace, metrics.emitter.enabled, metrics.emitter.writer, metrics.emitter.clock = previous


def dimensions(record: dict[str, Any]) -> list[list[str]]:
    definitions = cast("list[dict[str, Any]]", record["_aws"]["CloudWatchMetrics"])
    return cast("list[list[str]]", definitions[0]["Dimensions"])


def test_safety_checks_are_counted_by_check_and_decision(lines: list[dict[str, Any]]) -> None:
    emit_safety_check("moderation", "review", latency_ms=42.5)

    [record] = lines
    assert dimensions(record) == [["Check", "Decision"]]
    assert (record["Check"], record["Decision"], record["SafetyChecks"]) == ("moderation", "review", 1)
    assert record["SafetyCheckLatency"] == 42.5


def test_an_unavailable_scanner_names_the_provider_as_a_property(lines: list[dict[str, Any]]) -> None:
    emit_scanner_unavailable("malware", "clamav")

    [record] = lines
    assert dimensions(record) == [["Check"]]
    assert (record["Check"], record["ScannerUnavailable"], record["provider"]) == ("malware", 1, "clamav")


def test_media_spend_is_counted_by_kind(lines: list[dict[str, Any]]) -> None:
    emit_media_spend("generated_image", provider="openai", cost_micros=60_000)
    emit_media_spend("stock_search", provider="pixabay", cost_micros=0)

    generated, searched = lines
    assert dimensions(generated) == [["Kind"]]
    assert (generated["Kind"], generated["MediaItems"], generated["MediaSpendMicros"]) == ("generated_image", 1, 60_000)
    assert (searched["Kind"], searched["provider"], searched["MediaSpendMicros"]) == ("stock_search", "pixabay", 0)


def test_signature_and_certificate_ages_feed_their_alarms(lines: list[dict[str, Any]]) -> None:
    emit_malware_signature_age(30.0)
    emit_signing_certificate_days_left(12.0)

    signatures, certificate = lines
    assert (signatures["Scanner"], signatures["MalwareSignatureAgeHours"]) == ("clamav", 30.0)
    assert (certificate["Signer"], certificate["SigningCertificateDaysLeft"]) == ("c2pa", 12.0)
