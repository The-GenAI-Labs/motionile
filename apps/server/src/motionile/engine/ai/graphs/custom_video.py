from typing import Any, Final

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph  # type: ignore[reportMissingTypeStubs]

from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.generate_video import CompiledGraph, NodeFunction, after_generation, after_review, bind
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.nodes.composition import run_compose
from motionile.engine.ai.nodes.custom_context import run_custom_context
from motionile.engine.ai.nodes.finalize import run_finalize
from motionile.engine.ai.nodes.intake import run_custom_scenes, run_intake, run_reject
from motionile.engine.ai.nodes.render import run_render
from motionile.engine.ai.nodes.repair import run_repair
from motionile.engine.ai.nodes.validate import run_validate
from motionile.engine.ai.nodes.visual_review import run_visual_review
from motionile.engine.ai.nodes.voice import run_voice

CUSTOM_NODES: Final[dict[Stage, NodeFunction]] = {
    Stage.INTAKE: run_intake,
    Stage.CONTEXT: run_custom_context,
    Stage.VOICE: run_voice,
    Stage.SCENES: run_custom_scenes,
    Stage.COMPOSE: run_compose,
    Stage.VALIDATE: run_validate,
    Stage.VISUAL_REVIEW: run_visual_review,
    Stage.REPAIR: run_repair,
    Stage.REJECT: run_reject,
    Stage.RENDER: run_render,
    Stage.FINALIZE: run_finalize,
}
CUSTOM_EDGES: Final[tuple[tuple[Stage, Stage], ...]] = (
    (Stage.INTAKE, Stage.CONTEXT),
    (Stage.CONTEXT, Stage.VOICE),
    (Stage.VOICE, Stage.SCENES),
    (Stage.COMPOSE, Stage.VALIDATE),
    (Stage.RENDER, Stage.FINALIZE),
)


def on_blocking_issues(state: PipelineState) -> str:
    return Stage.REPAIR.value if state.get("auto_repair", False) else Stage.REJECT.value


def after_submitted_scenes(state: PipelineState) -> str:
    return on_blocking_issues(state) if state.get("issues") else Stage.COMPOSE.value


def after_custom_validation(state: PipelineState) -> str:
    if state.get("issues"):
        return on_blocking_issues(state)
    return Stage.VISUAL_REVIEW.value if state.get("auto_repair", False) else Stage.RENDER.value


def build_custom_graph(deps: PipelineDependencies, checkpointer: BaseCheckpointSaver[Any]) -> CompiledGraph:
    graph = StateGraph(PipelineState)
    for stage, node in CUSTOM_NODES.items():
        graph.add_node(stage.value, bind(deps, node))  # type: ignore[reportUnknownMemberType]
    graph.add_edge(START, Stage.INTAKE.value)
    for source, target in CUSTOM_EDGES:
        graph.add_edge(source.value, target.value)
    graph.add_conditional_edges(
        Stage.SCENES.value,
        after_submitted_scenes,
        [Stage.REPAIR.value, Stage.REJECT.value, Stage.COMPOSE.value],
    )
    graph.add_conditional_edges(Stage.REPAIR.value, after_generation, [Stage.REPAIR.value, Stage.COMPOSE.value])
    graph.add_conditional_edges(
        Stage.VALIDATE.value,
        after_custom_validation,
        [Stage.REPAIR.value, Stage.REJECT.value, Stage.VISUAL_REVIEW.value, Stage.RENDER.value],
    )
    graph.add_conditional_edges(Stage.VISUAL_REVIEW.value, after_review, [Stage.REPAIR.value, Stage.RENDER.value])
    graph.add_edge(Stage.REJECT.value, END)
    graph.add_edge(Stage.FINALIZE.value, END)
    return graph.compile(checkpointer=checkpointer)  # type: ignore[reportUnknownMemberType]
