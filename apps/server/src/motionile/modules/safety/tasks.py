from typing import Final, Protocol

import structlog

from motionile.core.clock import Clock, SystemClock
from motionile.core.config import Settings, get_settings
from motionile.core.metrics import emit_malware_signature_age, emit_scanner_unavailable
from motionile.core.tasks.registry import Queue, periodic_task
from motionile.engine.safety.malware import ClamdClient, ClamdVersion

logger = structlog.get_logger(__name__)

CLAMAV_PROVIDER: Final = "clamav"


class VersionSource(Protocol):
    async def version(self) -> ClamdVersion | None: ...


def signature_client_for(settings: Settings) -> ClamdClient | None:
    safety = settings.safety
    if settings.is_fake_providers or safety.clamd_host is None:
        return None
    return ClamdClient(safety.clamd_host, safety.clamd_port, safety.clamd_timeout_seconds)


async def measure_signature_age(source: VersionSource, clock: Clock) -> float | None:
    version = await source.version()
    if version is None:
        logger.warning("safety.malware_version_unavailable")
        emit_scanner_unavailable("malware", CLAMAV_PROVIDER)
        return None
    age = version.signature_age_hours(clock.now())
    if age is None:
        logger.warning("safety.malware_database_date_unknown", program=version.program)
        return None
    emit_malware_signature_age(age)
    logger.info("safety.malware_signature_age", hours=round(age, 1), database=version.database_version)
    return age


@periodic_task(name="safety.malware_signature_age", queue=Queue.DEFAULT, cron="17 * * * *")
async def report_malware_signature_age() -> None:
    client = signature_client_for(get_settings())
    if client is None:
        return
    await measure_signature_age(client, SystemClock())
