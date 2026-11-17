from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

import structlog
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.db import after_commit
from motionile.core.pagination import Cursor
from motionile.engine.audio.models import WordTiming
from motionile.engine.studio import (
    AnyOp,
    AssetCatalog,
    PublicOp,
    StoredOp,
    StudioErrorCode,
    StudioOpError,
    TimelineDocument,
    apply_batch,
    empty_document,
    inverse_ops,
)
from motionile.engine.studio.ops import AddCaptionsFromTranscriptOp, op_texts
from motionile.engine.studio.prepare import prepare_edit
from motionile.modules.media import studio_export_work_prefix, studio_media_prefix, studio_private_prefix
from motionile.modules.studio.charges import settle_removed_export
from motionile.modules.studio.domain import (
    MAX_HISTORY,
    SNAPSHOT_EVERY,
    RevisionAuthor,
    RevisionKind,
)
from motionile.modules.studio.exceptions import (
    StudioDisabledError,
    StudioNothingToRedoError,
    StudioNothingToUndoError,
    StudioProjectLimitError,
    StudioProjectNotFoundError,
    StudioRestoreUnavailableError,
    StudioRevisionNotFoundError,
    StudioVersionConflictError,
    operation_problem,
)
from motionile.modules.studio.models import StudioProject, StudioRevision
from motionile.modules.studio.ports import StudioDeps
from motionile.modules.studio.repository import StudioStore
from motionile.modules.studio.schemas import (
    ProjectCreateRequest,
    ProjectSummaryView,
    ProjectView,
    RevisionCreateRequest,
    RevisionDetailView,
    RevisionResultView,
    StudioRevisionView,
)
from motionile.modules.studio.views import (
    catalog_of,
    document_of,
    history_of,
    load_transcripts,
    project_summary,
    project_view,
)

STORED_OPS: Final = TypeAdapter(list[StoredOp])
SCREEN_CHUNK_CHARS: Final = 2000
DEFAULT_SUMMARIES: Final = {
    RevisionKind.CREATE: "Created the project",
    RevisionKind.UNDO: "Undid an edit",
    RevisionKind.REDO: "Redid an edit",
    RevisionKind.RESTORE: "Restored an earlier version",
}

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Listing[ItemT]:
    items: list[ItemT]
    next_cursor: Cursor | None


@dataclass(frozen=True, slots=True)
class Change:
    after: TimelineDocument
    ops: Sequence[AnyOp]
    inverse: Sequence[AnyOp]
    author: RevisionAuthor
    kind: RevisionKind
    summary: str
    target: int | None = None


def next_cursor[RowT: StudioProject | StudioRevision](rows: Sequence[RowT], limit: int) -> Cursor | None:
    if len(rows) > limit > 0:
        last = rows[limit - 1]
        return Cursor(last.created_at, last.id)
    return None


def dump_ops(ops: Sequence[AnyOp]) -> list[dict[str, Any]]:
    return [op.model_dump(mode="json") for op in ops]


def stored_ops(payload: dict[str, Any], name: str) -> list[AnyOp]:
    return list(STORED_OPS.validate_python(payload.get(name, [])))


def revision_view(revision: StudioRevision) -> StudioRevisionView:
    return StudioRevisionView(
        number=revision.number,
        author=RevisionAuthor(revision.author),
        kind=RevisionKind(revision.kind),
        summary=revision.summary,
        target_number=revision.target_number,
        op_count=revision.op_count,
        created_at=revision.created_at,
    )


def screening_chunks(texts: Sequence[str]) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for text in (item.strip() for item in texts):
        if not text:
            continue
        if current and size + len(text) + 1 > SCREEN_CHUNK_CHARS:
            chunks.append("\n".join(current))
            current, size = [], 0
        current.append(text)
        size += len(text) + 1
    if current:
        chunks.append("\n".join(current))
    return chunks


def expanded_caption_texts(requested: Sequence[PublicOp], applied: Sequence[PublicOp]) -> list[str]:
    supplied = set(op_texts(requested))
    return [
        text
        for op in applied
        if isinstance(op, AddCaptionsFromTranscriptOp)
        for text in op_texts([op])
        if text not in supplied
    ]


def pushed(stack: list[int], number: int) -> list[int]:
    return [*stack, number][-MAX_HISTORY:]


def history_after(history: tuple[list[int], list[int]], change: Change, number: int) -> dict[str, list[int]]:
    undo, redo = history
    if change.kind is RevisionKind.UNDO and change.target is not None:
        return {"undo": undo[:-1], "redo": pushed(redo, change.target)}
    if change.kind is RevisionKind.REDO and change.target is not None:
        return {"undo": pushed(undo, change.target), "redo": redo[:-1]}
    return {"undo": pushed(undo, number), "redo": []}


def checked_inverse(before: TimelineDocument, after: TimelineDocument, assets: AssetCatalog) -> list[AnyOp]:
    inverse = inverse_ops(before, after)
    if apply_batch(after, inverse, assets, validate_each=False) != before:
        raise StudioOpError(StudioErrorCode.INVALID_DOCUMENT, "the edit cannot be undone exactly")
    return inverse


class StudioService:
    def __init__(self, deps: StudioDeps) -> None:
        self._deps = deps

    @property
    def deps(self) -> StudioDeps:
        return self._deps

    def store(self, session: AsyncSession) -> StudioStore:
        return self._deps.store_factory(session)

    async def require_enabled(self, session: AsyncSession) -> None:
        if not (await self._deps.settings.limits(session)).enabled:
            raise StudioDisabledError

    async def owned_project(
        self, store: StudioStore, user_id: UUID, project_id: UUID, *, lock: bool = False
    ) -> StudioProject:
        project = await store.project(user_id, project_id, lock=lock)
        if project is None:
            raise StudioProjectNotFoundError
        return project

    async def view(self, session: AsyncSession, project: StudioProject) -> ProjectView:
        assets = await self.store(session).assets(project.user_id, project.id)
        return await project_view(
            project,
            assets,
            self._deps.urls,
            self._deps.url_ttl,
            expires_at=self._deps.clock.now() + self._deps.url_ttl,
        )

    async def screen_texts(self, user_id: UUID, texts: Sequence[str]) -> None:
        for chunk in screening_chunks(texts):
            await self._deps.screen.screen(user_id, chunk)

    async def create_project(self, user_id: UUID, request: ProjectCreateRequest) -> ProjectView:
        await self.screen_texts(user_id, [request.name])
        async with self._deps.transaction() as session:
            await self.require_enabled(session)
            store = self.store(session)
            await store.lock_user(user_id)
            limit = (await self._deps.settings.limits(session)).max_projects_per_user
            if await store.count_projects(user_id) >= limit:
                raise StudioProjectLimitError(extensions={"limit": limit})
            document = empty_document(
                request.name, request.aspect, request.fps, (self._deps.new_id(), self._deps.new_id())
            )
            project = StudioProject(
                user_id=user_id,
                name=document.name,
                aspect=document.aspect,
                fps=document.fps,
                duration_ms=0,
                version=1,
                document=document.model_dump(mode="json"),
                history={"undo": [], "redo": []},
            )
            await store.add(project)
            await store.add(
                StudioRevision(
                    project_id=project.id,
                    user_id=user_id,
                    number=1,
                    author=RevisionAuthor.USER.value,
                    kind=RevisionKind.CREATE.value,
                    target_number=None,
                    summary=DEFAULT_SUMMARIES[RevisionKind.CREATE],
                    op_count=0,
                    has_snapshot=True,
                    payload={"ops": [], "inverse": [], "snapshot": document.model_dump(mode="json")},
                )
            )
            return await self.view(session, project)

    async def list_projects(self, user_id: UUID, cursor: Cursor | None, limit: int) -> Listing[ProjectSummaryView]:
        async with self._deps.transaction() as session:
            rows = await self.store(session).projects(user_id, cursor, limit)
        return Listing([project_summary(row) for row in rows[:limit]], next_cursor(rows, limit))

    async def get_project(self, user_id: UUID, project_id: UUID) -> ProjectView:
        async with self._deps.transaction() as session:
            project = await self.owned_project(self.store(session), user_id, project_id)
            return await self.view(session, project)

    async def delete_project(self, user_id: UUID, project_id: UUID) -> None:
        async with self._deps.transaction() as session:
            store = self.store(session)
            await self.owned_project(store, user_id, project_id, lock=True)
            exports = await store.active_exports(user_id, project_id)
            for export in exports:
                await settle_removed_export(self._deps, session, export)
            await store.delete_project(user_id, project_id)
            work = [studio_export_work_prefix(export.id) for export in exports]
            storage = self._deps.storage

            async def remove_objects() -> None:
                for prefix in (
                    studio_media_prefix(user_id, project_id),
                    studio_private_prefix(user_id, project_id),
                    *work,
                ):
                    await storage.delete_prefix(prefix)

            after_commit(session, remove_objects)

    async def rename_project(self, user_id: UUID, project_id: UUID, name: str, base_version: int) -> RevisionResultView:
        request = RevisionCreateRequest.model_validate(
            {
                "baseVersion": base_version,
                "ops": [{"op": "set_project", "name": name}],
                "summary": "Renamed the project",
            }
        )
        return await self.apply_revision(user_id, project_id, request)

    async def apply_revision(
        self,
        user_id: UUID,
        project_id: UUID,
        request: RevisionCreateRequest,
        *,
        author: RevisionAuthor = RevisionAuthor.USER,
    ) -> RevisionResultView:
        await self.screen_texts(user_id, op_texts(request.ops))
        transcripts = await self._transcripts_for(user_id, project_id, request.ops)
        async with self._deps.transaction() as session:
            await self.require_enabled(session)
            store = self.store(session)
            project = await self.owned_project(store, user_id, project_id)
            self._require_version(project, request.base_version)
            assets = catalog_of(await store.assets(user_id, project_id))
            try:
                edit = prepare_edit(document_of(project), request.ops, assets, transcripts, self._deps.new_id)
            except StudioOpError as error:
                raise operation_problem(error) from None
        await self.screen_texts(user_id, expanded_caption_texts(request.ops, edit.ops))
        async with self._deps.transaction() as session:
            store = self.store(session)
            project = await self.owned_project(store, user_id, project_id, lock=True)
            self._require_version(project, request.base_version)
            assets = catalog_of(await store.assets(user_id, project_id))
            before = document_of(project)
            try:
                inverse = checked_inverse(before, edit.document, assets)
            except StudioOpError as error:
                raise operation_problem(error) from None
            change = Change(
                after=edit.document,
                ops=edit.ops,
                inverse=inverse,
                author=author,
                kind=RevisionKind.EDIT,
                summary=request.summary or "Edited the timeline",
            )
            return await self._result(session, project, change)

    async def commit_change(self, session: AsyncSession, project: StudioProject, change: Change) -> StudioRevision:
        store = self.store(session)
        number = project.version + 1
        has_snapshot = number % SNAPSHOT_EVERY == 0 or change.kind is RevisionKind.RESTORE
        payload: dict[str, Any] = {"ops": dump_ops(change.ops), "inverse": dump_ops(change.inverse)}
        if has_snapshot:
            payload["snapshot"] = change.after.model_dump(mode="json")
        revision = StudioRevision(
            project_id=project.id,
            user_id=project.user_id,
            number=number,
            author=change.author.value,
            kind=change.kind.value,
            target_number=change.target,
            summary=change.summary[:200],
            op_count=len(change.ops),
            has_snapshot=has_snapshot,
            payload=payload,
        )
        await store.add(revision)
        project.document = change.after.model_dump(mode="json")
        project.version = number
        project.name = change.after.name
        project.aspect = change.after.aspect
        project.fps = change.after.fps
        project.duration_ms = change.after.duration_ms
        project.history = history_after(history_of(project), change, number)
        await store.add(project)
        return revision

    async def undo(self, user_id: UUID, project_id: UUID, base_version: int) -> RevisionResultView:
        async with self._deps.transaction() as session:
            store = self.store(session)
            project = await self.owned_project(store, user_id, project_id, lock=True)
            self._require_version(project, base_version)
            undo, _ = history_of(project)
            if not undo:
                raise StudioNothingToUndoError
            target = await self._revision(store, user_id, project_id, undo[-1])
            assets = catalog_of(await store.assets(user_id, project_id))
            before = document_of(project)
            try:
                after = apply_batch(before, stored_ops(target.payload, "inverse"), assets, validate_each=False)
                inverse = checked_inverse(before, after, assets)
            except StudioOpError as error:
                raise operation_problem(error) from None
            change = Change(
                after=after,
                ops=stored_ops(target.payload, "inverse"),
                inverse=inverse,
                author=RevisionAuthor.USER,
                kind=RevisionKind.UNDO,
                summary=f"Undid: {target.summary}",
                target=target.number,
            )
            return await self._result(session, project, change)

    async def redo(self, user_id: UUID, project_id: UUID, base_version: int) -> RevisionResultView:
        async with self._deps.transaction() as session:
            store = self.store(session)
            project = await self.owned_project(store, user_id, project_id, lock=True)
            self._require_version(project, base_version)
            _, redo = history_of(project)
            if not redo:
                raise StudioNothingToRedoError
            target = await self._revision(store, user_id, project_id, redo[-1])
            assets = catalog_of(await store.assets(user_id, project_id))
            before = document_of(project)
            ops = stored_ops(target.payload, "ops")
            try:
                after = apply_batch(before, ops, assets, validate_each=False)
                inverse = checked_inverse(before, after, assets)
            except StudioOpError as error:
                raise operation_problem(error) from None
            change = Change(
                after=after,
                ops=ops,
                inverse=inverse,
                author=RevisionAuthor.USER,
                kind=RevisionKind.REDO,
                summary=f"Redid: {target.summary}",
                target=target.number,
            )
            return await self._result(session, project, change)

    async def restore(self, user_id: UUID, project_id: UUID, number: int, base_version: int) -> RevisionResultView:
        async with self._deps.transaction() as session:
            store = self.store(session)
            project = await self.owned_project(store, user_id, project_id, lock=True)
            self._require_version(project, base_version)
            if number >= project.version:
                raise StudioRevisionNotFoundError
            assets = catalog_of(await store.assets(user_id, project_id))
            target = await self.document_at(store, user_id, project_id, number, assets)
            before = document_of(project)
            try:
                ops = inverse_ops(target, before)
                after = apply_batch(before, ops, assets, validate_each=False)
                inverse = checked_inverse(before, after, assets)
            except StudioOpError:
                raise StudioRestoreUnavailableError from None
            change = Change(
                after=after,
                ops=ops,
                inverse=inverse,
                author=RevisionAuthor.USER,
                kind=RevisionKind.RESTORE,
                summary=f"Restored version {number}",
                target=number,
            )
            return await self._result(session, project, change)

    async def document_at(
        self, store: StudioStore, user_id: UUID, project_id: UUID, number: int, assets: AssetCatalog
    ) -> TimelineDocument:
        base = await store.latest_snapshot(user_id, project_id, number)
        if base is None:
            raise StudioRestoreUnavailableError
        current = TimelineDocument.model_validate(base.payload["snapshot"])
        try:
            for revision in await store.revisions_between(user_id, project_id, base.number, number):
                current = apply_batch(current, stored_ops(revision.payload, "ops"), assets, validate_each=False)
        except StudioOpError:
            raise StudioRestoreUnavailableError from None
        return current

    async def list_revisions(
        self, user_id: UUID, project_id: UUID, cursor: Cursor | None, limit: int
    ) -> Listing[StudioRevisionView]:
        async with self._deps.transaction() as session:
            store = self.store(session)
            await self.owned_project(store, user_id, project_id)
            rows = await store.revisions(user_id, project_id, cursor, limit)
        return Listing([revision_view(row) for row in rows[:limit]], next_cursor(rows, limit))

    async def get_revision(self, user_id: UUID, project_id: UUID, number: int) -> RevisionDetailView:
        async with self._deps.transaction() as session:
            store = self.store(session)
            await self.owned_project(store, user_id, project_id)
            revision = await self._revision(store, user_id, project_id, number)
        base = revision_view(revision)
        return RevisionDetailView(**base.model_dump(), ops=stored_ops(revision.payload, "ops"))

    async def _revision(self, store: StudioStore, user_id: UUID, project_id: UUID, number: int) -> StudioRevision:
        revision = await store.revision(user_id, project_id, number)
        if revision is None:
            raise StudioRevisionNotFoundError
        return revision

    async def _result(self, session: AsyncSession, project: StudioProject, change: Change) -> RevisionResultView:
        revision = await self.commit_change(session, project, change)
        logger.info(
            "studio.revision_saved",
            project_id=str(project.id),
            number=revision.number,
            kind=revision.kind,
            author=revision.author,
            ops=revision.op_count,
        )
        return RevisionResultView(
            revision=revision_view(revision), ops=list(change.ops), project=await self.view(session, project)
        )

    async def _transcripts_for(
        self, user_id: UUID, project_id: UUID, ops: Sequence[PublicOp]
    ) -> dict[str, list[WordTiming]]:
        if not any(isinstance(op, AddCaptionsFromTranscriptOp) for op in ops):
            return {}
        async with self._deps.transaction() as session:
            assets = await self.store(session).assets(user_id, project_id)
        return await load_transcripts(self._deps.storage, assets)

    @staticmethod
    def _require_version(project: StudioProject, base_version: int) -> None:
        if project.version != base_version:
            raise StudioVersionConflictError(project.version)
