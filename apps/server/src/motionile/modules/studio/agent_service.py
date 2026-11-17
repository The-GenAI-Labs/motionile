import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Final, Protocol, cast
from uuid import UUID

import anyio
import structlog

from motionile.core.errors import AppError
from motionile.engine.ai.llm.models import LlmError
from motionile.engine.ai.studio import (
    AgentAsset,
    AgentBudgetExceededError,
    AgentInputRefusedError,
    AgentOpsRejectedError,
    AgentTurnRequest,
    AgentTurnResult,
    TranscriptState,
)
from motionile.engine.studio import AssetCatalog, StudioOpError, apply_batch, op_texts
from motionile.modules.studio.domain import AGENT_TURN_REFERENCE, AssetStatus, RevisionAuthor, RevisionKind
from motionile.modules.studio.exceptions import (
    StudioAgentDisabledError,
    StudioVersionConflictError,
    operation_problem,
)
from motionile.modules.studio.ports import TextScreen
from motionile.modules.studio.schemas import AgentTurnCreateRequest, RevisionResultView
from motionile.modules.studio.service import Change, StudioService, checked_inverse, revision_view
from motionile.modules.studio.views import catalog_of, document_of, load_transcripts

TURN_RESERVATION_TTL: Final = timedelta(minutes=30)

logger = structlog.get_logger(__name__)

type Emit = Callable[[str, dict[str, Any]], Awaitable[None]]


class AgentRunner(Protocol):
    async def run(self, request: AgentTurnRequest, assets: AssetCatalog) -> AgentTurnResult: ...


@dataclass(frozen=True, slots=True)
class TurnFailure:
    code: str
    message: str


def failure_of(error: BaseException) -> TurnFailure:
    match error:
        case AgentInputRefusedError():
            return TurnFailure(error.code, "The request cannot be carried out.")
        case AgentOpsRejectedError():
            return TurnFailure(error.code, f"The agent could not produce a valid edit: {error.message}")
        case AgentBudgetExceededError():
            return TurnFailure("studio_agent_budget_exceeded", "The request needs more work than one turn allows.")
        case LlmError():
            return TurnFailure(error.code.value, "The assistant is unavailable. Try again shortly.")
        case AppError():
            return TurnFailure(error.code, error.detail or error.title)
        case _:
            return TurnFailure("internal_error", "Something went wrong. Nothing was changed or charged.")


class StudioAgentService:
    def __init__(self, studio: StudioService, runner: AgentRunner, screen: TextScreen) -> None:
        self._studio = studio
        self._runner = runner
        self._screen = screen

    async def prepare(self, user_id: UUID, project_id: UUID) -> None:
        async with self._studio.deps.transaction() as session:
            await self._studio.require_enabled(session)
            if not (await self._studio.deps.settings.limits(session)).agent_enabled:
                raise StudioAgentDisabledError
            await self._studio.owned_project(self._studio.store(session), user_id, project_id)

    async def run_turn(self, user_id: UUID, project_id: UUID, request: AgentTurnCreateRequest, emit: Emit) -> None:
        deps = self._studio.deps
        turn_id = UUID(deps.new_id())
        reserved = False
        try:
            async with deps.transaction() as session:
                store = self._studio.store(session)
                project = await self._studio.owned_project(store, user_id, project_id)
                if project.version != request.base_version:
                    raise StudioVersionConflictError(project.version)
                limits = await deps.settings.limits(session)
                amount = (await deps.settings.charging(session)).agent_turn_credits
                await deps.admission.admit(session, user_id, amount, counts_as_job=False)
                await deps.credits.reserve(
                    session, user_id, amount, AGENT_TURN_REFERENCE, turn_id, TURN_RESERVATION_TTL
                )
                reserved = True
                rows = await store.assets(user_id, project_id)
                document = document_of(project)
            await emit("turn.started", {"turnId": str(turn_id), "creditsReserved": amount})
            await self._screen.screen(user_id, request.message)
            transcripts = await load_transcripts(deps.storage, rows)
            agent_request = AgentTurnRequest(
                user_id=user_id,
                turn_id=turn_id,
                message=request.message,
                document=document,
                assets=[
                    AgentAsset(
                        id=str(row.id),
                        kind=cast("Any", row.kind),
                        source=row.source,
                        duration_ms=row.duration_ms,
                        has_audio=row.has_audio,
                        transcript=cast("TranscriptState", row.transcript_status),
                    )
                    for row in rows
                    if row.status == AssetStatus.READY.value
                ],
                transcripts=transcripts,
                max_steps=limits.agent_max_steps,
                token_budget=limits.agent_token_budget,
            )
            result = await self._runner.run(agent_request, catalog_of(rows))
            await self._studio.screen_texts(user_id, op_texts(result.ops))
            payload = await self._commit(user_id, project_id, request.base_version, turn_id, amount, result)
            reserved = False
            await emit("turn.completed", payload)
        except BaseException as error:
            if reserved:
                with anyio.CancelScope(shield=True):
                    await self._release(user_id, turn_id)
            if isinstance(error, asyncio.CancelledError) or not isinstance(error, Exception):
                raise
            failure = failure_of(error)
            logger.info("studio.agent_turn_failed", project_id=str(project_id), code=failure.code)
            await emit("turn.failed", {"turnId": str(turn_id), "code": failure.code, "message": failure.message})

    async def _commit(  # noqa: PLR0913, PLR0917
        self,
        user_id: UUID,
        project_id: UUID,
        base_version: int,
        turn_id: UUID,
        amount: int,
        result: AgentTurnResult,
    ) -> dict[str, Any]:
        deps = self._studio.deps
        async with deps.transaction() as session:
            store = self._studio.store(session)
            project = await self._studio.owned_project(store, user_id, project_id, lock=True)
            if project.version != base_version:
                raise StudioVersionConflictError(project.version)
            revision: RevisionResultView | None = None
            if result.ops:
                assets = catalog_of(await store.assets(user_id, project_id))
                before = document_of(project)
                try:
                    after = apply_batch(before, result.ops, assets)
                    inverse = checked_inverse(before, after, assets)
                except StudioOpError as error:
                    raise operation_problem(error) from None
                change = Change(
                    after=after,
                    ops=result.ops,
                    inverse=inverse,
                    author=RevisionAuthor.AGENT,
                    kind=RevisionKind.EDIT,
                    summary=result.summary,
                )
                saved = await self._studio.commit_change(session, project, change)
                revision = RevisionResultView(
                    revision=revision_view(saved),
                    ops=list(result.ops),
                    project=await self._studio.view(session, project),
                )
            charged = await deps.credits.commit(session, user_id, AGENT_TURN_REFERENCE, turn_id, amount)
        logger.info(
            "studio.agent_turn_completed",
            project_id=str(project_id),
            steps=result.steps,
            ops=len(result.ops),
            tokens=result.tokens,
        )
        return {
            "turnId": str(turn_id),
            "reply": result.reply,
            "summary": result.summary,
            "creditsCharged": charged,
            "steps": result.steps,
            "result": revision.model_dump(mode="json", by_alias=True) if revision is not None else None,
        }

    async def _release(self, user_id: UUID, turn_id: UUID) -> None:
        async with self._studio.deps.transaction() as session:
            await self._studio.deps.credits.release(session, user_id, AGENT_TURN_REFERENCE, turn_id)
