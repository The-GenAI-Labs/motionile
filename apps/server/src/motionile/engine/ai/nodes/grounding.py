from collections.abc import Mapping, Sequence

import structlog
from pydantic import JsonValue

from motionile.engine.ai.citations import CitationReport, append_sources_card, apply_citations
from motionile.engine.ai.graphs.events import EventType, emit
from motionile.engine.ai.graphs.stages import Stage
from motionile.engine.ai.llm.models import ModelOutputInvalidError
from motionile.engine.ai.nodes.blocks import storyboard_issues_text
from motionile.engine.ai.nodes.planning import PlanContext
from motionile.engine.ai.rag.overlap import NarrationSegment, OverlapFinding, SourcePassage, find_verbatim_overlaps
from motionile.engine.ai.storyboard import StoryboardIssue, StoryboardIssueCode
from motionile.engine.ai.storyboards import AnyStoryboard

logger = structlog.get_logger(__name__)


def overlap_runs(findings: Sequence[OverlapFinding]) -> dict[str, int]:
    runs: dict[str, int] = {}
    for finding in findings:
        runs[finding.scene_id] = max(runs.get(finding.scene_id, 0), finding.run_length)
    return runs


def overlap_issues(runs: Mapping[str, int]) -> list[StoryboardIssue]:
    return [
        StoryboardIssue(
            code=StoryboardIssueCode.SOURCE_OVERLAP,
            scene_id=scene_id,
            message=(
                f"Scene {scene_id} repeats {run} consecutive words of a cited source passage. "
                "Rewrite the narration in your own words and keep the same facts and the same citations."
            ),
            detail={"words": run},
        )
        for scene_id, run in runs.items()
    ]


async def measure_overlaps(plan: PlanContext, storyboard: AnyStoryboard) -> dict[str, int]:
    retriever = plan.deps.retriever
    cited = storyboard.cited_chunk_ids
    if retriever is None or not cited:
        return {}
    passages = await retriever.passages_by_ids(plan.job, cited)
    segments = [NarrationSegment(scene.id, scene.narration) for scene in storyboard.planned_scenes if scene.citations]
    sources = [SourcePassage(str(passage.chunk_id), passage.text) for passage in passages.items]
    findings = find_verbatim_overlaps(segments, sources, min_words=plan.deps.config.grounding_min_words)
    return overlap_runs(findings)


async def paraphrased(
    plan: PlanContext, storyboard: AnyStoryboard, runs: Mapping[str, int], key: str
) -> AnyStoryboard | None:
    text = storyboard_issues_text(overlap_issues(runs))
    try:
        candidate = await plan.request(key=f"{key}:paraphrase", previous=storyboard, issues_text=text)
    except ModelOutputInvalidError:
        logger.warning("ai.paraphrase_invalid", job_id=str(plan.job.id))
        return None
    normalized, _ = apply_citations(candidate, plan.chunk_ids)
    if plan.check(normalized):
        logger.warning("ai.paraphrase_rejected", job_id=str(plan.job.id))
        return None
    return normalized


async def ground(plan: PlanContext, storyboard: AnyStoryboard, *, key: str, stage: Stage) -> AnyStoryboard:
    normalized, report = apply_citations(storyboard, plan.chunk_ids)
    if not plan.grounded:
        return normalized
    runs = await measure_overlaps(plan, normalized)
    rewritten = False
    if runs and plan.deps.config.max_paraphrase_asks > 0:
        candidate = await paraphrased(plan, normalized, runs, key)
        if candidate is not None:
            normalized, rewritten = candidate, True
            runs = await measure_overlaps(plan, normalized)
    await announce(plan, stage, report, runs, rewritten=rewritten)
    return normalized


async def announce(
    plan: PlanContext, stage: Stage, report: CitationReport, runs: Mapping[str, int], *, rewritten: bool
) -> None:
    scene_ids: list[JsonValue] = list(runs)
    payload: dict[str, JsonValue] = {
        "citedScenes": report.cited_scenes,
        "droppedCitations": report.dropped,
        "paraphrased": rewritten,
        "overlappingScenes": scene_ids,
    }
    await emit(plan.deps, plan.job.id, EventType.GROUNDING_COMPLETED, stage, payload)
    if scene_ids:
        await emit(plan.deps, plan.job.id, EventType.GROUNDING_WARNING, stage, {"sceneIds": scene_ids})


async def finalize_storyboard(plan: PlanContext, storyboard: AnyStoryboard, *, key: str, stage: Stage) -> AnyStoryboard:
    grounded = await ground(plan, storyboard, key=key, stage=stage)
    if not plan.card_expected:
        return grounded
    return append_sources_card(grounded, plan.deps.config.limits)
