from collections.abc import Iterator
from typing import Any, cast

import orjson
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core import metrics
from motionile.core.config import AppEnv, AppSettings, ObservabilitySettings, Settings
from motionile.core.db import run_after_commit
from motionile.core.metrics import (
    MetricUnit,
    MetricValue,
    build_emf_record,
    configure_metrics,
    emit_after_commit,
    emit_failure,
    emit_http_request,
    emit_job_outcome,
    emit_mcp_request,
    emit_provider_spend,
    emit_queue_depth,
    emit_render,
)


class FakeSession:
    def __init__(self) -> None:
        self.info: dict[str, Any] = {}


@pytest.fixture
def lines() -> Iterator[list[dict[str, Any]]]:
    captured: list[dict[str, Any]] = []
    previous = (metrics.emitter.namespace, metrics.emitter.enabled, metrics.emitter.writer, metrics.emitter.clock)
    settings = Settings(app=AppSettings(env=AppEnv.CI), observability=ObservabilitySettings(metrics_emf_enabled=True))
    configure_metrics(settings, writer=lambda line: captured.append(orjson.loads(line)))
    metrics.emitter.clock = lambda: 1_700_000_000.5
    yield captured
    metrics.emitter.namespace, metrics.emitter.enabled, metrics.emitter.writer, metrics.emitter.clock = previous


def definition(record: dict[str, Any]) -> dict[str, Any]:
    return cast("dict[str, Any]", record["_aws"]["CloudWatchMetrics"][0])


def test_the_record_follows_the_embedded_metric_format() -> None:
    record = build_emf_record(
        namespace="Motionile/production",
        dimensions={"Service": "api"},
        metrics=[MetricValue("RequestLatency", 12.5, MetricUnit.MILLISECONDS), MetricValue("Requests", 1)],
        timestamp_ms=1_700_000_000_000,
        properties={"route": "/v1/jobs/{job_id}"},
    )

    assert record == {
        "route": "/v1/jobs/{job_id}",
        "Service": "api",
        "RequestLatency": 12.5,
        "Requests": 1,
        "_aws": {
            "Timestamp": 1_700_000_000_000,
            "CloudWatchMetrics": [
                {
                    "Namespace": "Motionile/production",
                    "Dimensions": [["Service"]],
                    "Metrics": [
                        {"Name": "RequestLatency", "Unit": "Milliseconds"},
                        {"Name": "Requests", "Unit": "Count"},
                    ],
                }
            ],
        },
    }


def test_properties_are_bounded_and_never_listed_as_dimensions() -> None:
    record = build_emf_record(
        namespace="Motionile/local",
        dimensions={"Kind": "payment"},
        metrics=[MetricValue("Failures", 1)],
        timestamp_ms=0,
        properties={"code": "x" * 500},
    )

    assert record["code"] == "x" * 200
    assert definition(record)["Dimensions"] == [["Kind"]]


def test_nothing_is_written_while_disabled() -> None:
    captured: list[bytes] = []
    previous = metrics.emitter.writer
    configure_metrics(Settings(), writer=captured.append)

    emit_http_request("api", "/v1/jobs", 200, 3.0)

    metrics.emitter.writer = previous
    assert captured == []
    assert metrics.emitter.namespace == "Motionile/local"


def test_one_line_per_metric_event_in_the_environment_namespace(lines: list[dict[str, Any]]) -> None:
    emit_http_request("mcp", "/mcp", 503, 40.0)

    [record] = lines
    assert definition(record)["Namespace"] == "Motionile/ci"
    assert record["_aws"]["Timestamp"] == 1_700_000_000_500
    assert (record["Service"], record["Requests"], record["ServerErrors"], record["RequestLatency"]) == (
        "mcp",
        1,
        1,
        40.0,
    )
    assert (record["route"], record["status"]) == ("/mcp", 503)


def test_streams_count_requests_without_a_latency(lines: list[dict[str, Any]]) -> None:
    emit_http_request("api", "/v1/jobs/{job_id}/events", 200, None)

    [record] = lines
    assert record["ServerErrors"] == 0
    assert "RequestLatency" not in record
    assert [metric["Name"] for metric in definition(record)["Metrics"]] == ["Requests", "ServerErrors"]


def test_job_render_failure_spend_and_queue_metrics(lines: list[dict[str, Any]]) -> None:
    emit_job_outcome("completed", fallback_scenes=2)
    emit_render(completed=True, render_seconds=90.0, video_seconds=60.0)
    emit_failure("webhook", "TimeoutError")
    emit_provider_spend(llm=True, provider="anthropic", stage="plan", cost_micros=1_500)
    emit_queue_depth("render", "todo", 3)

    job, render, failure, spend, queue = lines
    assert (job["Outcome"], job["Jobs"], job["JobsWithFallback"], job["FallbackScenes"]) == ("completed", 1, 1, 2)
    assert (render["Outcome"], render["RenderSeconds"], render["VideoSeconds"]) == ("completed", 90.0, 60.0)
    assert (failure["Kind"], failure["Failures"], failure["code"]) == ("webhook", 1, "TimeoutError")
    assert (spend["Kind"], spend["ProviderSpendMicros"], spend["provider"]) == ("llm", 1_500, "anthropic")
    assert definition(queue)["Dimensions"] == [["Queue", "Status"]]
    assert (queue["Queue"], queue["Status"], queue["QueueDepth"]) == ("render", "todo", 3)


def test_mcp_outcomes_collapse_to_ok_or_error_dimensions(lines: list[dict[str, Any]]) -> None:
    emit_mcp_request("create_video", "ok")
    emit_mcp_request("create_video", "insufficient_credits")

    ok, failed = lines
    assert (ok["Outcome"], ok["tool"], ok["McpRequests"]) == ("ok", "create_video", 1)
    assert (failed["Outcome"], failed["code"]) == ("error", "insufficient_credits")


async def test_after_commit_emission_waits_for_the_commit(lines: list[dict[str, Any]]) -> None:
    session = cast("AsyncSession", FakeSession())

    emit_after_commit(session, lambda: emit_job_outcome("failed"))
    assert lines == []
    await run_after_commit(session)

    [record] = lines
    assert (record["Outcome"], record["JobsWithFallback"]) == ("failed", 0)


def test_a_broken_stdout_never_raises(lines: list[dict[str, Any]]) -> None:
    def broken(_: bytes) -> None:
        raise OSError

    metrics.emitter.writer = broken

    emit_queue_depth("default", "doing", 1)

    assert lines == []
