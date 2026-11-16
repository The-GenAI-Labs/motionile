from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from typing import Final
from uuid import UUID, uuid5

from motionile.engine.ai.byom import (
    SubmissionProblem,
    authoring_guide,
    coverage_problems,
    estimated_total_ms,
    reserved_scene_problems,
    scene_estimates,
    storyboard_problems,
)
from motionile.engine.ai.citations import append_sources_card, sources_card_applies
from motionile.engine.ai.graphs.issues import job_budget_issues, module_issues
from motionile.engine.ai.guardrails import GuardResult, policy_message
from motionile.engine.ai.job_options import MAX_DURATION_SECONDS, MIN_DURATION_SECONDS, AspectName, JobOptions
from motionile.engine.ai.ports import CompositionIssue
from motionile.engine.ai.scenes.literals import scene_literals
from motionile.engine.ai.scenes.models import ComposableModule, SceneBudgets, SceneModuleV2
from motionile.engine.ai.scenes.style_tokens import style_tokens_for
from motionile.engine.ai.storyboard import (
    Storyboard,
    StoryboardExpectation,
    StoryboardLimits,
    validate_storyboard,
)
from motionile.engine.render.models import ValidationIssue, ValidationReport
from motionile.modules.generation.byom_schemas import (
    AuthoringGuideView,
    CustomRenderOptions,
    ReportEntryView,
    SandboxOutcome,
    SandboxSummaryView,
    SceneCheckView,
    SceneEstimateView,
    SceneValidationReport,
    StoryboardValidationReport,
)
from motionile.modules.generation.edits import storyboard_texts
from motionile.modules.generation.options import OptionInputs
from motionile.modules.generation.schemas import ValidationIssueView
from motionile.modules.generation.views import limits_view

PREFLIGHT_NAMESPACE: Final = UUID("0193f4a2-6c1e-7b8a-9d42-5e7f1c2b3a40")
MS_PER_SECOND: Final = 1_000
RETRY_AFTER_SECONDS: Final = 15
OPTIONS_PATH: Final = "options"
STORYBOARD_PATH: Final = "storyboard"
SCENES_PATH: Final = "scenes"
STYLE_NOT_FOUND: Final = "style_not_found"
STYLE_SKILL_ID_PATH: Final = "styleSkillId"
ASPECT_NOT_IN_STORYBOARD: Final = "aspect_not_in_storyboard"
COMPOSE_FAILED: Final = "compose_failed"
RUNTIME_UNAVAILABLE: Final = "runtime_unavailable"
RUNTIME_UNAVAILABLE_MESSAGE: Final = (
    "scene-module@2 needs runtime@1.2, which is not enabled on this server yet. Send scene-module@1 instead."
)


@dataclass(frozen=True, slots=True)
class StaticPolicy:
    budgets: SceneBudgets = field(default_factory=SceneBudgets)
    runtime_assets: Collection[str] | None = None
    runtime_one_two: bool = True


DEFAULT_STATIC_POLICY: Final = StaticPolicy()


@dataclass(frozen=True, slots=True)
class SandboxResult:
    outcome: SandboxOutcome
    report: ValidationReport | None = None


def preflight_scope(user_id: UUID) -> UUID:
    return uuid5(PREFLIGHT_NAMESPACE, f"scene-preflight:{user_id}")


def custom_key(client_key: str) -> str:
    return f"custom:{client_key}"


def seconds_of(storyboard: Storyboard) -> int:
    seconds = -(-storyboard.target_duration_ms // MS_PER_SECOND)
    return min(max(seconds, MIN_DURATION_SECONDS), MAX_DURATION_SECONDS)


def custom_inputs(storyboard: Storyboard, options: CustomRenderOptions) -> OptionInputs:
    return OptionInputs(
        duration_seconds=seconds_of(storyboard),
        aspects=list(storyboard.aspects),
        style=storyboard.style_skill,
        voice_id=options.voice_id,
        language=storyboard.language,
        review_storyboard=False,
        music_track_id=options.music_track_id,
        music_given=True,
        subtitles=options.subtitles,
        burn_in_subtitles=options.burn_in_subtitles,
        source_ids=list(options.source_ids),
        web_search=options.web_search,
        pinned_skill_ids=[options.style_skill_id] if options.style_skill_id is not None else [],
        show_sources_card=options.show_sources_card,
        custom=True,
    )


def with_custom_card(storyboard: Storyboard, options: JobOptions, limits: StoryboardLimits) -> Storyboard:
    if not options.show_sources_card or not storyboard.cited_chunk_ids:
        return storyboard
    if not sources_card_applies(storyboard.target_duration_ms, MAX_DURATION_SECONDS * MS_PER_SECOND):
        return storyboard
    return append_sources_card(storyboard, limits)


def own_style_problem(reason: str) -> SubmissionProblem:
    return SubmissionProblem(
        path=STYLE_SKILL_ID_PATH,
        code=reason,
        message="styleSkillId must be one of your own enabled style skills whose slug is the storyboard's styleSkill.",
    )


def expectation_of(storyboard: Storyboard, citation_ids: Collection[UUID]) -> StoryboardExpectation:
    return StoryboardExpectation(
        duration_ms=storyboard.target_duration_ms,
        aspects=storyboard.aspects,
        language=storyboard.language,
        style=storyboard.style_skill,
        citation_ids=citation_ids,
    )


def storyboard_checks(
    storyboard: Storyboard, limits: StoryboardLimits, citation_ids: Collection[UUID]
) -> list[SubmissionProblem]:
    issues = validate_storyboard(storyboard, expectation_of(storyboard, citation_ids), limits)
    return [*reserved_scene_problems(storyboard), *storyboard_problems(storyboard, issues)]


def style_problems(storyboard: Storyboard) -> list[SubmissionProblem]:
    if style_tokens_for(storyboard.style_skill) is not None:
        return []
    return [
        SubmissionProblem(
            path=f"{STORYBOARD_PATH}.styleSkill",
            code=STYLE_NOT_FOUND,
            message=f"The style {storyboard.style_skill} is not a built-in style.",
        )
    ]


def aspect_problems(storyboard: Storyboard, aspect: AspectName) -> list[SubmissionProblem]:
    if aspect in storyboard.aspects:
        return []
    return [
        SubmissionProblem(
            path="aspect",
            code=ASPECT_NOT_IN_STORYBOARD,
            message=f"The aspect {aspect} is not one of the storyboard aspects {list(storyboard.aspects)}.",
        )
    ]


def policy_issues(module: ComposableModule, policy: StaticPolicy) -> list[CompositionIssue]:
    return module_issues(module, budgets=policy.budgets, runtime_assets=policy.runtime_assets)


def runtime_problems(modules: Sequence[ComposableModule], policy: StaticPolicy) -> list[SubmissionProblem]:
    if policy.runtime_one_two:
        return []
    return [
        SubmissionProblem(path=f"{SCENES_PATH}.{index}", code=RUNTIME_UNAVAILABLE, message=RUNTIME_UNAVAILABLE_MESSAGE)
        for index, module in enumerate(modules)
        if isinstance(module, SceneModuleV2)
    ]


def module_static_problems(
    modules: Sequence[ComposableModule], policy: StaticPolicy = DEFAULT_STATIC_POLICY
) -> list[SubmissionProblem]:
    indexes = {module.scene_id: index for index, module in enumerate(modules)}
    problems = [
        SubmissionProblem(path=f"{SCENES_PATH}.{index}", code=issue.code, message=issue.message)
        for index, module in enumerate(modules)
        for issue in policy_issues(module, policy)
    ]
    problems.extend(
        SubmissionProblem(
            path=f"{SCENES_PATH}.{indexes.get(issue.scene_id or '', 0)}", code=issue.code, message=issue.message
        )
        for issue in job_budget_issues(modules, policy.budgets)
    )
    return [*runtime_problems(modules, policy), *problems]


def submission_texts(storyboard: Storyboard, modules: Sequence[ComposableModule]) -> list[str]:
    texts = sorted(storyboard_texts(storyboard))
    texts.extend(literal for literal in (scene_literals(module) for module in modules) if literal.strip())
    return texts


def refusal_problems(result: GuardResult) -> list[SubmissionProblem]:
    if result.allowed or result.code is None:
        return []
    return [SubmissionProblem(path=STORYBOARD_PATH, code=result.code.value, message=policy_message(result.code))]


def entry_view(problem: SubmissionProblem) -> ReportEntryView:
    return ReportEntryView(path=problem.path, code=problem.code, message=problem.message)


def storyboard_report(
    storyboard: Storyboard,
    limits: StoryboardLimits,
    errors: Sequence[SubmissionProblem],
    warnings: Sequence[SubmissionProblem],
) -> StoryboardValidationReport:
    estimates = scene_estimates(storyboard, limits)
    return StoryboardValidationReport(
        valid=not errors,
        errors=[entry_view(problem) for problem in errors],
        warnings=[entry_view(problem) for problem in warnings],
        target_duration_seconds=storyboard.target_duration_ms / MS_PER_SECOND,
        estimated_duration_seconds=estimated_total_ms(estimates) / MS_PER_SECOND,
        scenes=[
            SceneEstimateView(
                scene_id=estimate.scene_id,
                words=estimate.words,
                target_seconds=estimate.target_ms / MS_PER_SECOND,
                estimated_seconds=estimate.estimated_ms / MS_PER_SECOND,
                words_per_second=estimate.words_per_second,
            )
            for estimate in estimates
        ],
        limits=limits_view(limits),
    )


def static_issue_view(issue: CompositionIssue) -> ValidationIssueView:
    return ValidationIssueView(
        code=issue.code,
        severity=issue.severity,
        kind=issue.kind,
        message=issue.message,
        scene_id=issue.scene_id,
        aspect=issue.aspect,
        time_ms=issue.time_ms,
    )


def sandbox_issue_view(issue: ValidationIssue) -> ValidationIssueView:
    return ValidationIssueView(
        code=issue.code,
        severity=issue.severity,
        kind=issue.kind,
        message=issue.message,
        scene_id=issue.scene,
        aspect=issue.aspect,
        time_ms=issue.time_ms,
    )


def scene_checks(
    storyboard: Storyboard,
    modules: Sequence[ComposableModule],
    sandbox: ValidationReport | None,
    policy: StaticPolicy = DEFAULT_STATIC_POLICY,
) -> tuple[list[SceneCheckView], list[ValidationIssueView]]:
    known = {scene.id for scene in storyboard.scenes}
    grouped: dict[str, list[ValidationIssueView]] = {scene.id: [] for scene in storyboard.scenes}
    for module in modules:
        if module.scene_id in grouped:
            grouped[module.scene_id].extend(static_issue_view(issue) for issue in policy_issues(module, policy))
    for issue in job_budget_issues(modules, policy.budgets):
        if issue.scene_id in grouped:
            grouped[issue.scene_id].append(static_issue_view(issue))
    document: list[ValidationIssueView] = []
    for issue in sandbox.issues if sandbox is not None else ():
        view = sandbox_issue_view(issue)
        if issue.scene is not None and issue.scene in known:
            grouped[issue.scene].append(view)
        else:
            document.append(view)
    scenes = [
        SceneCheckView(scene_id=scene_id, valid=not any(view.severity == "error" for view in views), issues=views)
        for scene_id, views in grouped.items()
    ]
    return scenes, document


def scene_report(  # noqa: PLR0913
    storyboard: Storyboard,
    modules: Sequence[ComposableModule],
    aspect: AspectName,
    problems: Sequence[SubmissionProblem],
    sandbox: SandboxResult,
    *,
    policy: StaticPolicy = DEFAULT_STATIC_POLICY,
) -> SceneValidationReport:
    scenes, document = scene_checks(storyboard, modules, sandbox.report, policy)
    report = sandbox.report
    checked = report is not None
    errors = len(report.errors) if report is not None else 0
    clean = (
        not problems
        and all(scene.valid for scene in scenes)
        and not any(issue.severity == "error" for issue in document)
    )
    return SceneValidationReport(
        valid=checked and clean,
        sandbox_checked=checked,
        errors=[entry_view(problem) for problem in problems],
        scenes=scenes,
        document_issues=document,
        sandbox=SandboxSummaryView(
            checked=checked,
            outcome=sandbox.outcome,
            aspect=aspect,
            errors=errors,
            warnings=len(report.warnings) if report is not None else 0,
            retry_after_seconds=RETRY_AFTER_SECONDS if sandbox.outcome == "timed_out" else None,
        ),
    )


def problem_for_compose(message: str) -> SubmissionProblem:
    return SubmissionProblem(path=SCENES_PATH, code=COMPOSE_FAILED, message=message)


def guide_view() -> AuthoringGuideView:
    guide = authoring_guide()
    return AuthoringGuideView(
        runtime_version=guide.runtime_version,
        runtime_contract=guide.runtime_contract,
        guide=guide.guide,
        storyboard_schema=guide.storyboard_schema,
        scene_module_schema=guide.scene_module_schema,
        runtime_one_two_contract=guide.runtime_one_two_contract,
        scene_module_v2_schema=guide.scene_module_v2_schema,
        library_registry=guide.library_registry,
        component_catalog=guide.component_catalog,
        library_selection=guide.library_selection,
    )


def submission_problems(  # noqa: PLR0913
    storyboard: Storyboard,
    modules: Sequence[ComposableModule],
    limits: StoryboardLimits,
    citation_ids: Collection[UUID],
    *,
    auto_repair: bool,
    policy: StaticPolicy = DEFAULT_STATIC_POLICY,
) -> list[SubmissionProblem]:
    problems = [*storyboard_checks(storyboard, limits, citation_ids), *coverage_problems(storyboard, modules)]
    if auto_repair:
        problems.extend(runtime_problems(modules, policy))
    else:
        problems.extend(module_static_problems(modules, policy))
    return problems
