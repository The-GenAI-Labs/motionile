from uuid import UUID

import structlog

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.core.tasks.registry import Queue, periodic_task, task
from motionile.modules.publishing.publication_factory import dispatcher_for, reconciler_for, runner_for
from motionile.modules.publishing.scheduler import DispatchReport

logger = structlog.get_logger(__name__)


async def run_target_once(user_id: UUID, publication_id: UUID, target_id: UUID) -> None:
    resources = build_resources(get_settings(), application_name="motionile-publishing-target")
    try:
        await runner_for(resources).run(user_id, publication_id, target_id)
    finally:
        await resources.aclose()


async def reconcile_target_once(user_id: UUID, publication_id: UUID, target_id: UUID) -> None:
    resources = build_resources(get_settings(), application_name="motionile-publishing-reconcile")
    try:
        await reconciler_for(resources).run(user_id, publication_id, target_id)
    finally:
        await resources.aclose()


async def dispatch_due_once() -> DispatchReport:
    resources = build_resources(get_settings(), application_name="motionile-publishing-dispatch")
    try:
        return await dispatcher_for(resources).run_once()
    finally:
        await resources.aclose()


@task(name="publishing.run_target", queue=Queue.PUBLISHING)
async def run_target(user_id: str, publication_id: str, target_id: str) -> None:
    await run_target_once(UUID(user_id), UUID(publication_id), UUID(target_id))


@task(name="publishing.reconcile_target", queue=Queue.PUBLISHING)
async def reconcile_target(user_id: str, publication_id: str, target_id: str) -> None:
    await reconcile_target_once(UUID(user_id), UUID(publication_id), UUID(target_id))


@periodic_task(name="publishing.dispatch_due", queue=Queue.PUBLISHING, cron="* * * * *")
async def dispatch_due() -> None:
    report = await dispatch_due_once()
    if report.started or report.recovered:
        logger.info("publishing.dispatched", started=report.started, recovered=report.recovered)
