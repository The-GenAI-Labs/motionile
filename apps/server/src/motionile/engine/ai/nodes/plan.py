from typing import Final

from motionile.engine.ai.citations import rename_reserved_scene, without_sources_card
from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.errors import JobHeld, PipelineErrorCode, pipeline_error
from motionile.engine.ai.graphs.events import EventType, emit
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.graphs.state import PipelineState
from motionile.engine.ai.nodes.blocks import storyboard_issues_text
from motionile.engine.ai.nodes.common import hold_job, job_id_of, stage_scope
from motionile.engine.ai.nodes.grounding import finalize_storyboard
from motionile.engine.ai.nodes.moderation import blocked_error, content_issue_text, screen_storyboard
from motionile.engine.ai.nodes.planning import MAX_PLAN_ASKS, PlanContext
from motionile.engine.ai.ports import StoryboardOrigin
from motionile.engine.ai.storyboards import AnyStoryboard
from motionile.engine.safety import SafetyVerdict

MAX_CONTENT_ROUNDS: Final = 2


async def plan_valid_storyboard(
    plan: PlanContext, previous: AnyStoryboard | None, *, key: str, issues_text: str | None = None
) -> AnyStoryboard:
    candidate = previous
    codes: set[str] = set()
    for attempt in range(MAX_PLAN_ASKS):
        asked = await plan.request(key=f"{key}:{attempt}", previous=candidate, issues_text=issues_text)
        candidate = rename_reserved_scene(asked)
        issues = plan.check(candidate)
        if not issues:
            return candidate
        issues_text = storyboard_issues_text(issues)
        codes = {issue.code.value for issue in issues}
    raise pipeline_error(PipelineErrorCode.STORYBOARD_INVALID, ", ".join(sorted(codes)))


async def plan_screened_storyboard(
    plan: PlanContext, previous: AnyStoryboard | None
) -> tuple[AnyStoryboard, SafetyVerdict | None]:
    base = plan.state.get("base_version", 0)
    issues_text: str | None = None
    verdict: SafetyVerdict | None = None
    for round_index in range(MAX_CONTENT_ROUNDS):
        key = f"plan:{base}" if round_index == 0 else f"plan:{base}:content{round_index}"
        valid = await plan_valid_storyboard(plan, previous, key=key, issues_text=issues_text)
        storyboard = await finalize_storyboard(plan, valid, key=key, stage=Stage.PLAN)
        verdict = await screen_storyboard(plan.deps, plan.job, storyboard)
        if verdict is None or not verdict.blocked:
            return storyboard, verdict
        issues_text = content_issue_text()
    if verdict is not None:
        raise blocked_error(verdict)
    raise pipeline_error(PipelineErrorCode.CONTENT_BLOCKED)


async def run_plan(deps: PipelineDependencies, state: PipelineState) -> PipelineState:
    job_id = job_id_of(state)
    async with stage_scope(deps, job_id, Stage.PLAN):
        latest = await deps.store.latest_storyboard(job_id)
        if latest is not None and latest.version > state.get("base_version", 0):
            return {"planned_version": latest.version, "instructions": None}
        job = await deps.store.snapshot(job_id)
        plan = await PlanContext.load(deps, state, job)
        previous = latest.content if latest is not None else (job.parent.storyboard if job.parent else None)
        storyboard, verdict = await plan_screened_storyboard(
            plan, without_sources_card(previous) if previous is not None else None
        )
        held = verdict is not None and verdict.held
        if held:
            await hold_job(deps, job_id, Stage.PLAN, verdict.review_id if verdict else None)
        origin = StoryboardOrigin.PLANNER if latest is None else StoryboardOrigin.REGENERATION
        stored = await deps.store.save_storyboard(job_id, storyboard, origin)
        payload = {"version": stored.version, "sceneCount": len(storyboard.scenes)}
        await emit(deps, job_id, EventType.STORYBOARD_READY, Stage.PLAN, payload)
        if held:
            raise JobHeld(Stage.PLAN.value)
        return {"planned_version": stored.version, "instructions": None}
