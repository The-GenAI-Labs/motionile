import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

import orjson
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import Settings
from motionile.core.db import after_commit

NAMESPACE_PREFIX = "Motionile"
SERVER_ERROR_STATUS = 500
OK_OUTCOME = "ok"
ERROR_OUTCOME = "error"
MAX_PROPERTY_LENGTH = 200

type MetricWriter = Callable[[bytes], None]
type PropertyValue = str | int | float
type JobOutcome = Literal["completed", "failed", "cancelled"]
type FailureKind = Literal["payment", "webhook", "publishing"]
type SafetyCheckName = Literal["moderation", "injection", "child_safety", "malware", "likeness"]
type SafetyDecisionName = Literal["allow", "review", "block"]
type MediaSpendKind = Literal["generated_image", "stock_search", "stock_download"]


class MetricUnit(StrEnum):
    COUNT = "Count"
    MILLISECONDS = "Milliseconds"
    SECONDS = "Seconds"
    NONE = "None"


@dataclass(frozen=True, slots=True)
class MetricValue:
    name: str
    value: float
    unit: MetricUnit = MetricUnit.COUNT


def bounded(value: PropertyValue) -> PropertyValue:
    if isinstance(value, str):
        return value[:MAX_PROPERTY_LENGTH]
    return value


def build_emf_record(
    *,
    namespace: str,
    dimensions: Mapping[str, str],
    metrics: Sequence[MetricValue],
    timestamp_ms: int,
    properties: Mapping[str, PropertyValue] | None = None,
) -> dict[str, object]:
    record: dict[str, object] = {key: bounded(value) for key, value in (properties or {}).items()}
    record.update(dimensions)
    record.update({metric.name: metric.value for metric in metrics})
    record["_aws"] = {
        "Timestamp": timestamp_ms,
        "CloudWatchMetrics": [
            {
                "Namespace": namespace,
                "Dimensions": [list(dimensions)],
                "Metrics": [{"Name": metric.name, "Unit": metric.unit.value} for metric in metrics],
            }
        ],
    }
    return record


def write_to_stdout(line: bytes) -> None:
    stream = sys.stdout.buffer
    stream.write(line + b"\n")
    stream.flush()


def namespace_for(settings: Settings) -> str:
    return f"{NAMESPACE_PREFIX}/{settings.app.env.value}"


@dataclass
class MetricsEmitter:
    namespace: str = f"{NAMESPACE_PREFIX}/local"
    enabled: bool = False
    writer: MetricWriter = write_to_stdout
    clock: Callable[[], float] = field(default=time.time)

    def emit(
        self,
        dimensions: Mapping[str, str],
        metrics: Sequence[MetricValue],
        properties: Mapping[str, PropertyValue] | None = None,
    ) -> None:
        if not self.enabled or not metrics:
            return
        record = build_emf_record(
            namespace=self.namespace,
            dimensions=dimensions,
            metrics=metrics,
            timestamp_ms=int(self.clock() * 1000),
            properties=properties,
        )
        try:
            self.writer(orjson.dumps(record))
        except (OSError, ValueError):
            return


emitter = MetricsEmitter()


def emit_after_commit(session: AsyncSession, emit: Callable[[], None]) -> None:
    async def emit_committed() -> None:
        emit()

    after_commit(session, emit_committed)


def configure_metrics(settings: Settings, writer: MetricWriter = write_to_stdout) -> MetricsEmitter:
    emitter.namespace = namespace_for(settings)
    emitter.enabled = settings.observability.metrics_emf_enabled
    emitter.writer = writer
    return emitter


def emit_http_request(service: str, route: str, status: int, duration_ms: float | None) -> None:
    metrics = [
        MetricValue("Requests", 1),
        MetricValue("ServerErrors", 1 if status >= SERVER_ERROR_STATUS else 0),
    ]
    if duration_ms is not None:
        metrics.append(MetricValue("RequestLatency", duration_ms, MetricUnit.MILLISECONDS))
    emitter.emit({"Service": service}, metrics, {"route": route, "status": status})


def emit_job_outcome(outcome: JobOutcome, *, fallback_scenes: int = 0) -> None:
    emitter.emit(
        {"Outcome": outcome},
        [
            MetricValue("Jobs", 1),
            MetricValue("JobsWithFallback", 1 if fallback_scenes else 0),
            MetricValue("FallbackScenes", fallback_scenes),
        ],
    )


def emit_render(*, completed: bool, render_seconds: float, video_seconds: float) -> None:
    emitter.emit(
        {"Outcome": "completed" if completed else "failed"},
        [
            MetricValue("Renders", 1),
            MetricValue("RenderSeconds", render_seconds, MetricUnit.SECONDS),
            MetricValue("VideoSeconds", video_seconds, MetricUnit.SECONDS),
        ],
    )


def emit_failure(kind: FailureKind, code: str) -> None:
    emitter.emit({"Kind": kind}, [MetricValue("Failures", 1)], {"code": code})


def emit_provider_spend(*, llm: bool, provider: str, stage: str, cost_micros: int) -> None:
    emitter.emit(
        {"Kind": "llm" if llm else "other"},
        [MetricValue("ProviderSpendMicros", cost_micros, MetricUnit.NONE)],
        {"provider": provider, "stage": stage},
    )


def emit_mcp_request(tool: str, outcome: str) -> None:
    emitter.emit(
        {"Outcome": OK_OUTCOME if outcome == OK_OUTCOME else ERROR_OUTCOME},
        [MetricValue("McpRequests", 1)],
        {"tool": tool, "code": outcome},
    )


def emit_queue_depth(queue: str, status: str, count: int) -> None:
    emitter.emit({"Queue": queue, "Status": status}, [MetricValue("QueueDepth", count)])


def emit_safety_check(check: SafetyCheckName, decision: SafetyDecisionName, *, latency_ms: float) -> None:
    emitter.emit(
        {"Check": check, "Decision": decision},
        [MetricValue("SafetyChecks", 1), MetricValue("SafetyCheckLatency", latency_ms, MetricUnit.MILLISECONDS)],
    )


def emit_scanner_unavailable(check: SafetyCheckName, provider: str) -> None:
    emitter.emit({"Check": check}, [MetricValue("ScannerUnavailable", 1)], {"provider": provider})


def emit_media_spend(kind: MediaSpendKind, *, provider: str, cost_micros: int) -> None:
    emitter.emit(
        {"Kind": kind},
        [MetricValue("MediaItems", 1), MetricValue("MediaSpendMicros", cost_micros, MetricUnit.NONE)],
        {"provider": provider},
    )


def emit_malware_signature_age(age_hours: float) -> None:
    emitter.emit({"Scanner": "clamav"}, [MetricValue("MalwareSignatureAgeHours", age_hours, MetricUnit.NONE)])


def emit_signing_certificate_days_left(days_left: float) -> None:
    emitter.emit({"Signer": "c2pa"}, [MetricValue("SigningCertificateDaysLeft", days_left, MetricUnit.NONE)])
