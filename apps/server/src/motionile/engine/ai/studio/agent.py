from collections.abc import Sequence
from typing import Final, Protocol

import structlog

from motionile.engine.ai.guardrails.decision import GuardResult
from motionile.engine.ai.guardrails.rules import InputKind
from motionile.engine.ai.llm.config import RoutingProvider
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmClient, LlmTask
from motionile.engine.ai.llm.usage import estimate_blocks_tokens
from motionile.engine.ai.ports import PromptStore
from motionile.engine.ai.prompts.canary import OutputScanner
from motionile.engine.ai.prompts.delimit import DataBoundary
from motionile.engine.ai.prompts.render import render_active
from motionile.engine.ai.studio.models import (
    AGENT_GUARD_STAGE,
    AGENT_PROMPT_KEY,
    AGENT_STAGE,
    MAX_STEPS,
    AgentBudgetExceededError,
    AgentInputRefusedError,
    AgentOpsRejectedError,
    AgentOutput,
    AgentTurnRequest,
    AgentTurnResult,
)
from motionile.engine.ai.studio.prompt import agent_blocks
from motionile.engine.studio import AssetCatalog, PublicOp, StudioOpError
from motionile.engine.studio.ops import AddClipOp, IdFactory, SetClipPropertiesOp
from motionile.engine.studio.prepare import prepare_edit

GUARD_KIND: Final[InputKind] = "instructions"
SCAN_SOURCE: Final = "studio_agent_output"

logger = structlog.get_logger(__name__)


class TextGuard(Protocol):
    async def check(self, text: str, context: CallContext, kind: InputKind) -> GuardResult: ...


def stage_context(request: AgentTurnRequest, stage: str, suffix: str) -> CallContext:
    return CallContext(user_id=request.user_id, job_id=None, stage=stage, call_key=f"studio:{request.turn_id}:{suffix}")


def texts_of(ops: Sequence[PublicOp]) -> list[str]:
    texts: list[str] = []
    for op in ops:
        if isinstance(op, AddClipOp) and op.clip.text is not None:
            texts.append(op.clip.text.content)
        if isinstance(op, SetClipPropertiesOp) and op.text is not None:
            texts.append(op.text.content)
    return texts


class StudioAgent:
    def __init__(  # noqa: PLR0913, PLR0917
        self,
        llm: LlmClient,
        prompts: PromptStore,
        guard: TextGuard,
        routes: RoutingProvider,
        assets: AssetCatalog,
        new_id: IdFactory,
    ) -> None:
        self._llm = llm
        self._prompts = prompts
        self._guard = guard
        self._routes = routes
        self._assets = assets
        self._new_id = new_id

    async def run(self, request: AgentTurnRequest) -> AgentTurnResult:
        await self._check_message(request)
        prompt = await self._prompts.active(AGENT_PROMPT_KEY)
        system = render_active(prompt)
        scanner = OutputScanner(await self._prompts.all_active())
        previous: AgentOutput | None = None
        issues: list[str] = []
        tokens = 0
        last_error: StudioOpError | None = None
        steps = min(max(request.max_steps, 1), MAX_STEPS)
        for step in range(steps):
            blocks = agent_blocks(
                request.document,
                request.assets,
                request.transcripts,
                request.message,
                DataBoundary.new(),
                previous=previous,
                issues=issues,
            )
            route = (await self._routes.routing()).route(LlmTask.STUDIO_AGENT)
            planned = estimate_blocks_tokens([system], blocks) + route.max_output_tokens
            if tokens + planned > request.token_budget:
                raise AgentBudgetExceededError(step)
            call = LlmCall(
                task=LlmTask.STUDIO_AGENT,
                context=stage_context(request, AGENT_STAGE, f"step:{step}"),
                system_blocks=[system],
                user_blocks=blocks,
            )
            result = await self._llm.generate(call, AgentOutput)
            tokens += result.usage.input_tokens + result.usage.output_tokens
            output = result.output
            self._scan(scanner, output)
            try:
                edit = prepare_edit(request.document, output.ops, self._assets, request.transcripts, self._new_id)
            except StudioOpError as error:
                last_error = error
                previous = output
                issues = [f"operation {error.op_index}: {error.code.value}: {error.message}"]
                logger.info("studio.agent_ops_rejected", code=error.code.value, step=step + 1)
                continue
            return AgentTurnResult(
                reply=output.reply,
                summary=output.summary or output.reply[:200],
                ops=edit.ops,
                document=edit.document,
                steps=step + 1,
                tokens=tokens,
            )
        code = last_error.code.value if last_error is not None else "studio_agent_failed"
        message = last_error.message if last_error is not None else "the agent did not produce an edit"
        raise AgentOpsRejectedError(code, message, steps)

    async def _check_message(self, request: AgentTurnRequest) -> None:
        verdict = await self._guard.check(
            request.message, stage_context(request, AGENT_GUARD_STAGE, "guard"), GUARD_KIND
        )
        if not verdict.allowed and verdict.code is not None:
            raise AgentInputRefusedError(verdict.code.value)

    @staticmethod
    def _scan(scanner: OutputScanner, output: AgentOutput) -> None:
        for text in (output.reply, output.summary, *texts_of(output.ops)):
            if text:
                scanner.ensure_clean_text(text, source=SCAN_SOURCE)
