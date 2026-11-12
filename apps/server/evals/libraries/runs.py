from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final

from evals.context import SuiteContext
from evals.errors import EvalError
from evals.harness import RigParts, build_rig, make_job
from evals.judge import Judge, VisionVerdict, vision_mean
from evals.libraries.assets import SeedAssetCatalog, seed_slugs
from evals.libraries.checker import (
    CapturedFrame,
    FrameRenderer,
    LibraryChecker,
    ObservedChecker,
    SandboxRenderer,
    identical_share,
    sampled,
)
from evals.libraries.needs import budget_violations, selection_matches
from evals.libraries.planning import PinnedPlanLlm, pinned_storyboard
from evals.library_datasets import LibraryCase, Need
from evals.results import Measurement
from evals.skill_library import LibrarySkillCatalog
from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.run import RunOutcome
from motionile.engine.ai.ports import CompositionCheck
from motionile.engine.ai.scenes.models import ComposableModule, SceneBudgets
from motionile.engine.ai.storyboard import Storyboard
from motionile.engine.render.models import IssueCode
from motionile.engine.render.runtime.components import ComponentCatalog, load_component_catalog

if TYPE_CHECKING:
    from motionile.engine.render.sandbox import RenderSandbox

NAMESPACE: Final = "libraries"
HEAVY_CODES: Final = frozenset({IssueCode.SCENE_TOO_HEAVY.value})


class LibraryRunFailedError(EvalError):
    code = "eval_graph_failed"


class CompositionMissingError(EvalError):
    code = "eval_composition_missing"


@dataclass(frozen=True, slots=True)
class LibraryRunArtifacts:
    case_id: str
    needs: tuple[Need, ...]
    modules: tuple[ComposableModule | None, ...]
    final_check: CompositionCheck
    first_render: tuple[CapturedFrame, ...] = field(repr=False)
    second_render: tuple[CapturedFrame, ...] = field(repr=False)
    budget_findings: int = 0
    vision: VisionVerdict | None = None


def library_dependencies(deps: PipelineDependencies, budgets: SceneBudgets) -> PipelineDependencies:
    config = replace(deps.config, runtime_one_two=True, budgets=budgets)
    return replace(deps, config=config, runtime_assets=SeedAssetCatalog())


def heavy_issues(check: CompositionCheck) -> int:
    return sum(1 for issue in check.issues if issue.code in HEAVY_CODES)


@dataclass(frozen=True, slots=True)
class LibraryBench:
    checker: ObservedChecker
    renderer: FrameRenderer
    budgets: SceneBudgets = field(default_factory=SceneBudgets)


def sandbox_bench(sandbox: "RenderSandbox") -> LibraryBench:
    return LibraryBench(checker=LibraryChecker(sandbox), renderer=SandboxRenderer(sandbox))


async def run_library_case(context: SuiteContext, bench: LibraryBench, case: LibraryCase) -> LibraryRunArtifacts:
    catalog = load_component_catalog()
    checker = bench.checker
    budgets = bench.budgets
    async with context.sessions.open(NAMESPACE, case.id) as session:
        storyboard = pinned_storyboard(case)
        parts = RigParts(
            llm=PinnedPlanLlm(session.llm, storyboard),
            prompts=context.prompts,
            checker=checker,
            embedder=session.embedder,
            limits=context.limits,
        )
        job = make_job(query=case.query, duration_seconds=case.duration_seconds, aspects=case.aspects)
        rig = await build_rig(job, parts, LibrarySkillCatalog(session.embedder))
        rig.deps = library_dependencies(rig.deps, budgets)
        outcome = await rig.run()
        narration = rig.store.narration_document
        if outcome is not RunOutcome.FINISHED or narration is None:
            raise LibraryRunFailedError(rig.store.failure[0] if rig.store.failure else outcome.value)
        if checker.last_check is None or not checker.last_html:
            raise CompositionMissingError
        records = {record.scene_id: record.module for record in rig.store.records.values()}
        modules = tuple(records.get(scene.id) for scene in storyboard.scenes)
        final_check = checker.last_check
        first = await bench.renderer.render(checker.last_html, narration, case.aspects)
        second = await bench.renderer.render(checker.last_html, narration, case.aspects)
        vision = await judged(session.judge, case, storyboard, first)
        findings = budget_findings(modules, catalog, budgets) + heavy_issues(final_check)
    return LibraryRunArtifacts(
        case_id=case.id,
        needs=case.needs,
        modules=modules,
        final_check=final_check,
        first_render=tuple(first),
        second_render=tuple(second),
        budget_findings=findings,
        vision=vision,
    )


def budget_findings(
    modules: tuple[ComposableModule | None, ...], catalog: ComponentCatalog, budgets: SceneBudgets
) -> int:
    present = [module for module in modules if module is not None]
    return budget_violations(present, catalog=catalog, budgets=budgets, runtime_assets=seed_slugs())


async def judged(
    judge: Judge | None, case: LibraryCase, storyboard: Storyboard, frames: list[CapturedFrame]
) -> VisionVerdict | None:
    if judge is None or not frames:
        return None
    return await judge.vision(case.id, storyboard, await sampled(frames))


def library_scores(artifacts: LibraryRunArtifacts, catalog: ComponentCatalog) -> dict[str, Measurement]:
    matched = [
        selection_matches(need, module, catalog)
        for need, module in zip(artifacts.needs, artifacts.modules, strict=True)
    ]
    scores = {
        "selection_accuracy": Measurement(sum(1 for hit in matched if hit) / len(matched), len(matched)),
        "budget_violations": Measurement(float(artifacts.budget_findings)),
        "determinism_rate": Measurement(
            identical_share(artifacts.first_render, artifacts.second_render), len(artifacts.first_render)
        ),
    }
    if artifacts.vision is not None:
        score = vision_mean(artifacts.vision)
        if score is not None:
            scores["vision_quality"] = Measurement(score)
    return scores
