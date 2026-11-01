from dataclasses import dataclass, replace
from uuid import UUID

from motionile.engine.ai.citations import sources_card_applies
from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.llm.models import LlmCall, LlmTask
from motionile.engine.ai.nodes.blocks import (
    PlanFlags,
    instructions_block,
    plan_context,
    query_block,
    storyboard_block,
)
from motionile.engine.ai.nodes.calls import PLANNER_KEY, load_selected, plan_metadata, system_blocks, user_skill_blocks
from motionile.engine.ai.nodes.common import call_context
from motionile.engine.ai.ports import JobSnapshot, SelectedSkills
from motionile.engine.ai.references.blocks import document_blocks, memory_block
from motionile.engine.ai.storyboard import (
    Storyboard,
    StoryboardExpectation,
    StoryboardIssue,
    StoryboardLimits,
    validate_storyboard,
)

MAX_PLAN_ASKS = 2


@dataclass(frozen=True, slots=True)
class PlanContext:
    deps: PipelineDependencies
    job: JobSnapshot
    state: PipelineState
    skills: SelectedSkills
    reference_blocks: tuple[str, ...] = ()

    @classmethod
    async def load(cls, deps: PipelineDependencies, state: PipelineState, job: JobSnapshot) -> "PlanContext":
        skills = await load_selected(deps, state, job.user_id)
        return cls(deps, job, state, skills, tuple(await reference_blocks_of(deps, state, job)))

    @property
    def chunk_ids(self) -> frozenset[UUID]:
        return frozenset(UUID(chunk_id) for chunk_id in self.state.get("chunk_ids", []))

    @property
    def grounded(self) -> bool:
        return bool(self.chunk_ids)

    @property
    def card_expected(self) -> bool:
        return (
            self.grounded
            and self.job.options.show_sources_card
            and sources_card_applies(self.job.options.target_duration_ms, self.deps.config.max_duration_ms)
        )

    @property
    def limits(self) -> StoryboardLimits:
        base = self.deps.config.limits
        return replace(base, max_scenes=base.max_scenes - 1) if self.card_expected else base

    @property
    def expectation(self) -> StoryboardExpectation:
        options = self.job.options
        return StoryboardExpectation(
            duration_ms=options.target_duration_ms,
            aspects=options.aspects,
            language=options.language,
            style=options.style,
        )

    @property
    def scenes_to_change(self) -> list[str]:
        revision = self.job.options.revision
        return list(revision.scene_ids) if revision is not None else []

    @property
    def instructions(self) -> str | None:
        regenerated = self.state.get("instructions")
        if regenerated:
            return regenerated
        revision = self.job.options.revision
        return revision.instructions if revision is not None else None

    def check(self, storyboard: Storyboard) -> list[StoryboardIssue]:
        return validate_storyboard(storyboard, self.expectation, self.limits)

    def context_block(self) -> str:
        return plan_context(
            self.job,
            [skill.summary.slug for skill in self.skills.visual],
            self.state.get("context_text", ""),
            self.limits,
            self.scenes_to_change,
            PlanFlags(grounded=self.grounded, closing_card=self.card_expected),
        )

    def leading_blocks(self) -> list[str]:
        return [*user_skill_blocks(self.skills.all), self.context_block(), *self.reference_blocks]

    async def request(self, *, key: str, previous: Storyboard | None, issues_block: str | None) -> Storyboard:
        blocks = [*self.leading_blocks(), query_block(self.job)]
        if self.instructions:
            blocks.append(instructions_block(self.instructions))
        if previous is not None:
            blocks.append(storyboard_block(previous))
        if issues_block is not None:
            blocks.append(issues_block)
        call = LlmCall(
            task=LlmTask.PLAN,
            context=call_context(self.job, Stage.PLAN, key),
            system_blocks=await system_blocks(self.deps, PLANNER_KEY, self.skills.all),
            user_blocks=blocks,
            metadata=plan_metadata(self.job),
        )
        return (await self.deps.llm.generate(call, Storyboard)).output


async def memory_blocks_of(deps: PipelineDependencies, state: PipelineState, job: JobSnapshot) -> list[str]:
    memory_ids = [UUID(memory_id) for memory_id in state.get("memory_ids", [])]
    if not memory_ids or deps.memory is None:
        return []
    recalled = await deps.memory.by_ids(job, memory_ids)
    return [memory_block(recalled)] if recalled.items else []


async def reference_blocks_of(deps: PipelineDependencies, state: PipelineState, job: JobSnapshot) -> list[str]:
    blocks = await memory_blocks_of(deps, state, job)
    chunk_ids = [UUID(chunk_id) for chunk_id in state.get("chunk_ids", [])]
    if chunk_ids and deps.retriever is not None:
        passages = await deps.retriever.passages_by_ids(job, chunk_ids)
        order = {chunk_id: position for position, chunk_id in enumerate(chunk_ids)}
        ordered = sorted(passages.items, key=lambda passage: order.get(passage.chunk_id, len(order)))
        blocks.extend(document_blocks(ordered))
    return blocks
