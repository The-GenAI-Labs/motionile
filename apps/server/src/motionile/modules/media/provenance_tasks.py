from typing import Final

import structlog

from motionile.core.clock import Clock, SystemClock
from motionile.core.config import Settings, get_settings
from motionile.core.tasks.registry import Queue, periodic_task
from motionile.modules.media.provenance_signing import ProvenanceConfigurationError, content_signer_for

CERTIFICATE_EXPIRY_TASK: Final = "media.report_signing_certificate_expiry"

logger = structlog.get_logger(__name__)


def report_certificate_expiry(settings: Settings, clock: Clock) -> bool:
    try:
        signer = content_signer_for(settings)
    except ProvenanceConfigurationError:
        logger.warning("media.provenance_signer_unconfigured")
        return False
    if signer is None:
        return False
    signer.report_certificate_expiry(clock.now())
    return True


@periodic_task(name=CERTIFICATE_EXPIRY_TASK, queue=Queue.RENDER, cron="17 * * * *")
async def report_signing_certificate_expiry() -> None:
    report_certificate_expiry(get_settings(), SystemClock())
