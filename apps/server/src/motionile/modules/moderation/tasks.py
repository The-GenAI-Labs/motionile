import structlog

from motionile.core.config import get_settings
from motionile.core.resources import Resources, build_resources
from motionile.core.tasks.registry import Queue, periodic_task
from motionile.modules.moderation.adapters import fast_creators, moderation_deps_for
from motionile.modules.moderation.service import VelocityDetector, VelocityResult

logger = structlog.get_logger(__name__)


async def detect_velocity(resources: Resources) -> VelocityResult:
    detector = VelocityDetector(moderation_deps_for(resources), fast_creators)
    async with resources.database.transaction() as session:
        return await detector.run(session)


@periodic_task(name="moderation.detect_job_velocity", queue=Queue.DEFAULT, cron="*/10 * * * *")
async def detect_job_velocity() -> None:
    resources = build_resources(get_settings(), application_name="motionile-moderation-velocity")
    try:
        await detect_velocity(resources)
    finally:
        await resources.aclose()
