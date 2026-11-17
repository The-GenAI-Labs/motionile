from motionile.modules.studio.agent_service import StudioAgentService
from motionile.modules.studio.asset_service import StudioAssetService
from motionile.modules.studio.dependencies import StudioServiceDep
from motionile.modules.studio.domain import (
    AGENT_TURN_REFERENCE,
    EXPORT_REFERENCE,
    AssetStatus,
    ExportResolution,
    ExportSource,
    ExportStatus,
    RevisionAuthor,
    RevisionKind,
)
from motionile.modules.studio.exceptions import (
    StudioExportNotFoundError,
    StudioProjectNotFoundError,
    StudioVersionConflictError,
)
from motionile.modules.studio.export_service import ExportRequestContext, StudioExportService
from motionile.modules.studio.factory import (
    studio_agent_service_for,
    studio_asset_service_for,
    studio_export_service_for,
    studio_service_for,
)
from motionile.modules.studio.hooks import register_hooks
from motionile.modules.studio.models import StudioAsset, StudioExport, StudioProject, StudioRevision
from motionile.modules.studio.router import studio_router
from motionile.modules.studio.schemas import (
    ExportCreateRequest,
    ExportEstimateView,
    ExportView,
    ProjectSummaryView,
    ProjectView,
    RevisionCreateRequest,
    RevisionResultView,
)
from motionile.modules.studio.service import StudioService

register_hooks()

__all__ = [
    "AGENT_TURN_REFERENCE",
    "EXPORT_REFERENCE",
    "AssetStatus",
    "ExportCreateRequest",
    "ExportEstimateView",
    "ExportRequestContext",
    "ExportResolution",
    "ExportSource",
    "ExportStatus",
    "ExportView",
    "ProjectSummaryView",
    "ProjectView",
    "RevisionAuthor",
    "RevisionCreateRequest",
    "RevisionKind",
    "RevisionResultView",
    "StudioAgentService",
    "StudioAsset",
    "StudioAssetService",
    "StudioExport",
    "StudioExportNotFoundError",
    "StudioExportService",
    "StudioProject",
    "StudioProjectNotFoundError",
    "StudioRevision",
    "StudioService",
    "StudioServiceDep",
    "StudioVersionConflictError",
    "studio_agent_service_for",
    "studio_asset_service_for",
    "studio_export_service_for",
    "studio_router",
    "studio_service_for",
]
