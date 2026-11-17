from typing import Final
from uuid import UUID

from motionile.core.resources import Resources
from motionile.mcp.links import WebLinks
from motionile.mcp.models.studio import (
    EditStudioProjectInput,
    EditStudioProjectResult,
    ExportStudioProjectInput,
    StudioAssetItem,
    StudioExportItem,
    StudioExportResult,
    StudioProjectDetail,
    StudioProjectList,
    StudioProjectSummary,
)
from motionile.mcp.ports import ReservationHook
from motionile.modules.studio import (
    ExportCreateRequest,
    ExportRequestContext,
    ExportResolution,
    ExportSource,
    ProjectView,
    RevisionAuthor,
    RevisionCreateRequest,
    studio_export_service_for,
    studio_service_for,
)

RECENT_EXPORTS: Final = 5
POLL_AFTER_SECONDS: Final = 10


class StudioAdapter:
    def __init__(self, resources: Resources, links: WebLinks) -> None:
        self._resources = resources
        self._links = links

    async def projects(self, user_id: UUID, cursor: str | None, limit: int) -> StudioProjectList:
        codec = self._resources.cursor_codec
        listing = await studio_service_for(self._resources).list_projects(
            user_id, codec.decode(cursor) if cursor else None, limit
        )
        return StudioProjectList(
            projects=[
                StudioProjectSummary(
                    id=str(item.id),
                    name=item.name,
                    aspect=item.aspect,
                    duration_ms=item.duration_ms,
                    version=item.version,
                    updated_at=item.updated_at.isoformat(),
                    web_url=self._links.studio_project(item.id),
                )
                for item in listing.items
            ],
            next_cursor=codec.encode(listing.next_cursor) if listing.next_cursor is not None else None,
        )

    async def project(self, user_id: UUID, project_id: UUID) -> StudioProjectDetail:
        view = await studio_service_for(self._resources).get_project(user_id, project_id)
        return await self._detail(user_id, view)

    async def edit(self, user_id: UUID, args: EditStudioProjectInput) -> EditStudioProjectResult:
        request = RevisionCreateRequest(base_version=args.base_version, ops=args.ops, summary=args.summary)
        result = await studio_service_for(self._resources).apply_revision(
            user_id, args.project_id, request, author=RevisionAuthor.USER
        )
        return EditStudioProjectResult(
            revision_number=result.revision.number,
            version=result.project.version,
            op_count=result.revision.op_count,
            summary=result.revision.summary,
            project=await self._detail(user_id, result.project),
        )

    async def estimate(self, user_id: UUID, project_id: UUID, resolution: str) -> int:
        view = await studio_export_service_for(self._resources).estimate(
            user_id, project_id, ExportResolution(resolution)
        )
        return view.credits

    async def export(
        self, user_id: UUID, args: ExportStudioProjectInput, *, on_reserved: ReservationHook
    ) -> StudioExportResult:
        view = await studio_export_service_for(self._resources).create(
            user_id,
            args.project_id,
            ExportCreateRequest(resolution=ExportResolution(args.resolution), base_version=args.base_version),
            ExportRequestContext(
                source=ExportSource.MCP,
                idempotency_key=f"mcp:{args.idempotency_key}",
                max_credits=args.max_credits,
                on_reserved=on_reserved,
            ),
        )
        return StudioExportResult(
            export_id=str(view.id),
            project_id=str(view.project_id),
            status=view.status.value,
            resolution=view.resolution.value,
            credits_reserved=view.credits_reserved,
            poll_after_seconds=POLL_AFTER_SECONDS,
            web_url=self._links.studio_project(view.project_id),
        )

    async def _detail(self, user_id: UUID, view: ProjectView) -> StudioProjectDetail:
        exports = await studio_export_service_for(self._resources).list_exports(user_id, view.id, None, RECENT_EXPORTS)
        return StudioProjectDetail(
            id=str(view.id),
            name=view.name,
            aspect=view.aspect,
            fps=view.fps,
            duration_ms=view.duration_ms,
            version=view.version,
            document=view.document,
            assets=[
                StudioAssetItem(
                    id=str(asset.id),
                    kind=asset.kind,
                    source=asset.source.value,
                    status=asset.status.value,
                    label=asset.label,
                    duration_ms=asset.duration_ms,
                    has_audio=asset.has_audio,
                    transcript=asset.transcript.value,
                )
                for asset in view.assets
            ],
            exports=[
                StudioExportItem(
                    id=str(export.id),
                    status=export.status.value,
                    progress=export.progress,
                    resolution=export.resolution.value,
                    credits_reserved=export.credits_reserved,
                    credits_charged=export.credits_charged,
                    video_url=export.video_url,
                    error_code=export.error_code,
                    created_at=export.created_at.isoformat(),
                )
                for export in exports.items
            ],
            can_undo=view.can_undo,
            can_redo=view.can_redo,
            web_url=self._links.studio_project(view.id),
        )
