from motionile.engine.ai.citations import rename_reserved_scene, without_sources_card
from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.errors import PipelineErrorCode, pipeline_error
from motionile.engine.ai.graphs.events import EventType, emit
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.nodes.blocks import storyboard_issues_block
from motionile.engine.ai.nodes.common import job_id_of, stage_scope
from motionile.engine.ai.nodes.grounding import finalize_storyboard
from motionile.engine.ai.nodes.planning import MAX_PLAN_ASKS, PlanContext
from motionile.engine.ai.ports import StoryboardOrigin
from motionile.engine.ai.storyboard import Storyboard


async def plan_valid_storyboard(plan: PlanContext, previous: Storyboard | None) -> Storyboard:
    base = plan.state.get("base_version", 0)
    candidate = previous
    issues_block: str | None = None
    codes: set[str] = set()
    for attempt in range(MAX_PLAN_ASKS):
        asked = await plan.request(key=f"plan:{base}:{attempt}", previous=candidate, issues_block=issues_block)
        candidate = rename_reserved_scene(asked)
        issues = plan.check(candidate)
        if not issues:
            return candidate
        issues_block = storyboard_issues_block(issues)
        codes = {issue.code.value for issue in issues}
    raise pipeline_error(PipelineErrorCode.STORYBOARD_INVALID, ", ".join(sorted(codes)))


async def run_plan(deps: PipelineDependencies, state: PipelineState) -> PipelineState:
    job_id = job_id_of(state)
    async with stage_scope(deps, job_id, Stage.PLAN):
        latest = await deps.store.latest_storyboard(job_id)
        if latest is not None and latest.version > state.get("base_version", 0):
            return {"planned_version": latest.version, "instructions": None}
        job = await deps.store.snapshot(job_id)
        plan = await PlanContext.load(deps, state, job)
        previous = latest.content if latest is not None else (job.parent.storyboard if job.parent else None)
        valid = await plan_valid_storyboard(plan, without_sources_card(previous) if previous is not None else None)
        base = state.get("base_version", 0)
        storyboard = await finalize_storyboard(plan, valid, key=f"plan:{base}", stage=Stage.PLAN)
        origin = StoryboardOrigin.PLANNER if latest is None else StoryboardOrigin.REGENERATION
        stored = await deps.store.save_storyboard(job_id, storyboard, origin)
        payload = {"version": stored.version, "sceneCount": len(storyboard.scenes)}
        await emit(deps, job_id, EventType.STORYBOARD_READY, Stage.PLAN, payload)
        return {"planned_version": stored.version, "instructions": None}
