import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.studio.domain import EXPORT_REFERENCE, ExportResolution, ExportStatus, output_exists
from motionile.modules.studio.models import StudioExport
from motionile.modules.studio.ports import StudioDeps

logger = structlog.get_logger(__name__)


async def charge_export(deps: StudioDeps, session: AsyncSession, export: StudioExport) -> int:
    charging = await deps.settings.charging(session)
    formula = charging.export_credits(export.duration_ms, ExportResolution(export.resolution))
    charged = await deps.credits.commit(
        session, export.user_id, EXPORT_REFERENCE, export.id, min(formula, export.credits_reserved)
    )
    await deps.settlement.settle(session, EXPORT_REFERENCE, export.id, charged=charged, released=False)
    return charged


async def release_export(deps: StudioDeps, session: AsyncSession, export: StudioExport) -> None:
    await deps.credits.release(session, export.user_id, EXPORT_REFERENCE, export.id)
    await deps.settlement.settle(session, EXPORT_REFERENCE, export.id, charged=None, released=True)


async def settle_removed_export(deps: StudioDeps, session: AsyncSession, export: StudioExport) -> None:
    if output_exists(ExportStatus(export.status), export.checkpoint):
        charged = await charge_export(deps, session, export)
        logger.info("studio.removed_export_charged", export_id=str(export.id), credits=charged)
        return
    await release_export(deps, session, export)
