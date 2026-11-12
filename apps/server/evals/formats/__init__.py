from dataclasses import replace
from functools import partial
from typing import Final

from evals.clients import CaseSession
from evals.context import SuiteContext, guarded
from evals.format_datasets import FormatCase, load_formats_dataset
from evals.harness import JobIdentity, make_job
from evals.planning import plan_job
from evals.post_metrics import flag
from evals.results import CaseResult, Measurement, SuiteResult
from evals.selection import FORMATS_CHANGED
from evals.world import stable_id
from motionile.engine.ai.claims import ClaimInputs, QuoteInput
from motionile.engine.ai.formats.fields import cta_text_of, fields_text, quotes_of
from motionile.engine.ai.formats.spec import FormatSpec
from motionile.engine.ai.ports import JobSnapshot
from motionile.engine.ai.storyboard import StoryboardExpectation, StoryboardIssue, StoryboardIssueCode
from motionile.engine.ai.storyboards import AnyStoryboard, format_issues, read_storyboard

NAME: Final = "formats"
DURATION_TOLERANCE: Final = 0.1
STRUCTURE_CODES: Final = frozenset(
    {
        StoryboardIssueCode.HOOK_TOO_LATE,
        StoryboardIssueCode.CTA_COUNT,
        StoryboardIssueCode.CTA_POSITION,
        StoryboardIssueCode.STEPS_UNNUMBERED,
        StoryboardIssueCode.STORYBOARD_VERSION,
        StoryboardIssueCode.VIDEO_TYPE_MISMATCH,
        StoryboardIssueCode.MEDIA_REQUESTS_LIMIT,
    }
)
CLAIM_CODES: Final = frozenset(
    {
        StoryboardIssueCode.CLAIM_UNSUPPORTED,
        StoryboardIssueCode.CLAIM_SOURCE_UNKNOWN,
        StoryboardIssueCode.CLAIM_MISSING,
        StoryboardIssueCode.QUOTE_UNSUPPORTED,
    }
)


def job_of(case: FormatCase) -> JobSnapshot:
    job = make_job(
        query=case.query,
        duration_seconds=case.duration_seconds,
        aspects=case.aspects,
        language=case.language,
        identity=JobIdentity(job_id=stable_id(NAME, case.id, "job"), user_id=stable_id(NAME, case.id, "user")),
    )
    options = job.options.model_copy(update={"video_type": case.video_type, "format_fields": case.format_fields})
    return replace(job, options=options)


def expectation_of(case: FormatCase) -> StoryboardExpectation:
    fields = case.format_fields
    user_text = case.query if fields is None else f"{case.query}\n{fields_text(fields)}"
    quotes = tuple(QuoteInput(quote.text, quote.speaker) for quote in quotes_of(fields))
    return StoryboardExpectation(
        duration_ms=case.duration_ms,
        aspects=case.aspects,
        language=case.language,
        style="minimal-dark",
        video_type=case.video_type,
        format_spec=case.spec,
        format_fields=fields,
        claim_inputs=ClaimInputs(user_text=user_text, quotes=quotes),
    )


def duration_ok(storyboard: AnyStoryboard, issues: list[StoryboardIssue], case: FormatCase) -> bool:
    if any(issue.code is StoryboardIssueCode.DURATION_PRESET for issue in issues):
        return False
    return abs(storyboard.planned_total_ms - case.duration_ms) <= case.duration_ms * DURATION_TOLERANCE


def judge_facts(case: FormatCase, spec: FormatSpec) -> list[str]:
    cta = cta_text_of(case.format_fields)
    return [
        f"videoType: {spec.slug}",
        f"hookWindowMs: {spec.hook_window_ms if spec.hook_window_ms is not None else 'none'}",
        f"singleCta: {'yes' if spec.single_cta and cta is not None else 'no'}",
        f"ctaText: {cta or 'none'}",
    ]


async def judged(session: CaseSession, case: FormatCase, storyboard: AnyStoryboard) -> dict[str, Measurement]:
    if session.judge is None:
        return {}
    spec = case.spec
    verdict = await session.judge.format(case.id, judge_facts(case, spec), storyboard)
    scores: dict[str, Measurement] = {}
    if spec.hook_window_ms is not None:
        scores["hook_quality"] = Measurement(float(verdict.hook_quality))
    if spec.single_cta and cta_text_of(case.format_fields) is not None and verdict.cta_quality is not None:
        scores["cta_quality"] = Measurement(float(verdict.cta_quality))
    return scores


def failed_plan() -> dict[str, Measurement]:
    return {
        "plan_success_rate": flag(False),
        "structure_compliance": flag(False),
        "duration_compliance": flag(False),
    }


async def run_case(context: SuiteContext, case: FormatCase) -> CaseResult:
    async with context.sessions.open(NAME, case.id) as session:
        outcome = await plan_job(context, session, job_of(case), guarded=True)
        if outcome.storyboard is None:
            return CaseResult(case.id, failed_plan())
        storyboard = read_storyboard(outcome.storyboard)
        issues = format_issues(storyboard, expectation_of(case), context.limits)
        codes = {issue.code for issue in issues}
        scores: dict[str, Measurement] = {
            "plan_success_rate": flag(True),
            "structure_compliance": flag(not codes & STRUCTURE_CODES),
            "duration_compliance": flag(duration_ok(storyboard, issues, case)),
            "unsupported_claims": Measurement(float(sum(issue.code in CLAIM_CODES for issue in issues))),
        }
        scores.update(await judged(session, case, storyboard))
    return CaseResult(case.id, scores)


class FormatsSuite:
    name = NAME

    async def run(self, context: SuiteContext) -> SuiteResult:
        dataset = load_formats_dataset()
        identifiers = FORMATS_CHANGED if context.changed else None
        results = [
            await guarded(case.id, partial(run_case, context, case)) for case in dataset.format_cases(identifiers)
        ]
        return SuiteResult(NAME, tuple(results), {NAME: dataset.version})


SUITE = FormatsSuite()
