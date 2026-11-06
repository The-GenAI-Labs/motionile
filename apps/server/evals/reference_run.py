from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from evals.capture import CapturingEmbedder, CapturingLlm, RecordingContext
from evals.harness import NodeFunction, RigParts, StaticChecker, build_rig
from evals.skill_library import LibrarySkillCatalog
from evals.world import Scope, ScopedMemoryRecall, ScopedPins, ScopedRetriever, ScopedUserSkills, World
from motionile.engine.ai.graphs.errors import PipelineError
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.llm.models import Embedder, LlmClient, LlmError
from motionile.engine.ai.nodes.context import run_context
from motionile.engine.ai.nodes.critique import run_critique
from motionile.engine.ai.nodes.plan import run_plan
from motionile.engine.ai.ports import ContextProvider, JobEventDraft, JobSnapshot, PromptStore
from motionile.engine.ai.references import (
    KnowledgeContextProvider,
    MemoryContextConfig,
    MemoryContextProvider,
)
from motionile.engine.ai.skills.ports import PinnedSkills, UserSkillCatalog
from motionile.engine.ai.storyboard import StoryboardLimits
from motionile.engine.ai.storyboards import AnyStoryboard

PLANNING_NODES: Final[tuple[NodeFunction, ...]] = (run_context, run_plan, run_critique)


@dataclass(frozen=True, slots=True)
class Ports:
    providers: Sequence[ContextProvider]
    user_skills: UserSkillCatalog
    pinned_skills: PinnedSkills
    retriever: ScopedRetriever
    memory: ScopedMemoryRecall | None = None


def build_ports(
    world: World,
    embedder: Embedder,
    *,
    scope: Scope = Scope.OWNER,
    memory: bool = False,
    knowledge: bool = False,
) -> Ports:
    retriever = ScopedRetriever(world, embedder, scope)
    providers: list[ContextProvider] = []
    recall = ScopedMemoryRecall(world, embedder, scope) if memory else None
    if recall is not None:
        providers.append(MemoryContextProvider(recall, MemoryContextConfig()))
    if knowledge:
        providers.append(KnowledgeContextProvider(retriever, embedder))
    return Ports(providers, ScopedUserSkills(world, embedder, scope), ScopedPins(world, scope), retriever, recall)


@dataclass(frozen=True, slots=True)
class ReferenceRun:
    job: JobSnapshot
    storyboard: AnyStoryboard | None
    error: str | None
    state: PipelineState
    llm: CapturingLlm
    embedder: CapturingEmbedder
    recorder: RecordingContext
    events: tuple[JobEventDraft, ...]

    @property
    def prompts(self) -> list[str]:
        return self.llm.prompts()

    @property
    def planner_prompts(self) -> list[str]:
        return [call.prompt for call in self.llm.calls if call.task.value == "plan"]


@dataclass(frozen=True, slots=True)
class RunInputs:
    llm: LlmClient
    embedder: Embedder
    prompts: PromptStore
    limits: StoryboardLimits
    world: World
    scope: Scope = Scope.OWNER
    memory: bool = False
    knowledge: bool = False


async def run_reference(
    job: JobSnapshot, inputs: RunInputs, nodes: Sequence[NodeFunction] = PLANNING_NODES
) -> ReferenceRun:
    llm = CapturingLlm(inputs.llm)
    embedder = CapturingEmbedder(inputs.embedder)
    recorder = RecordingContext()
    ports = build_ports(inputs.world, embedder, scope=inputs.scope, memory=inputs.memory, knowledge=inputs.knowledge)
    parts = RigParts(
        llm=llm,
        prompts=inputs.prompts,
        checker=StaticChecker(),
        embedder=embedder,
        limits=inputs.limits,
        providers=ports.providers,
        user_skills=ports.user_skills,
        pinned_skills=ports.pinned_skills,
        retriever=ports.retriever,
        memory=ports.memory,
        recorder=recorder,
    )
    rig = await build_rig(job, parts, LibrarySkillCatalog(embedder))
    state: PipelineState = {"job_id": str(job.id)}
    error: str | None = None
    try:
        for node in nodes:
            state = {**state, **await node(rig.deps, state)}
    except PipelineError as raised:
        error = raised.code
    except LlmError as raised:
        error = raised.code.value
    latest = rig.store.storyboards[-1].content if rig.store.storyboards else None
    return ReferenceRun(job, latest, error, state, llm, embedder, recorder, tuple(rig.store.events))
