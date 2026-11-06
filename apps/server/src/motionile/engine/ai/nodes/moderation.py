import json
from collections.abc import Sequence
from typing import Final

from motionile.engine.ai.graphs.deps import PipelineDependencies
from motionile.engine.ai.graphs.errors import PipelineError, PipelineErrorCode, pipeline_error
from motionile.engine.ai.guardrails.policy import POLICY_MESSAGES, PolicyCode
from motionile.engine.ai.ports import JobSnapshot
from motionile.engine.ai.storyboard import StoryboardIssueCode
from motionile.engine.ai.storyboards import AnyStoryboard
from motionile.engine.safety import Decision, SafetyVerdict, SubjectType, TextSubject
from motionile.engine.safety.types import MAX_SUBJECT_TEXT_CHARS

SEVERITY: Final = {Decision.ALLOW: 0, Decision.REVIEW: 1, Decision.BLOCK: 2}
CONTENT_ISSUE_MESSAGE: Final = (
    "The previous storyboard did not meet the content policy. Write a new storyboard on the same request "
    "that avoids harmful, hateful, sexual, violent or dangerous content."
)


def storyboard_texts(storyboard: AnyStoryboard) -> list[tuple[SubjectType, str]]:
    scenes = storyboard.planned_scenes
    header = "\n".join([storyboard.title, storyboard.summary, *(scene.goal for scene in scenes)])
    narration = "\n".join(scene.narration for scene in scenes)
    on_screen = "\n".join(item for scene in scenes for item in scene.on_screen_text)
    candidates = (
        (SubjectType.STORYBOARD, header),
        (SubjectType.NARRATION, narration),
        (SubjectType.ON_SCREEN_TEXT, on_screen),
    )
    return [(subject, text[:MAX_SUBJECT_TEXT_CHARS]) for subject, text in candidates if text.strip()]


def worst(verdicts: Sequence[SafetyVerdict]) -> SafetyVerdict | None:
    if not verdicts:
        return None
    return max(verdicts, key=lambda verdict: SEVERITY[verdict.decision])


async def screen_storyboard(
    deps: PipelineDependencies, job: JobSnapshot, storyboard: AnyStoryboard
) -> SafetyVerdict | None:
    safety = deps.safety
    if safety is None:
        return None
    verdicts = [
        await safety.check_text(TextSubject(subject, text, job.user_id, job_id=job.id, untrusted=False))
        for subject, text in storyboard_texts(storyboard)
    ]
    return worst(verdicts)


def content_issue_text() -> str:
    entry = {"code": StoryboardIssueCode.CONTENT_POLICY.value, "message": CONTENT_ISSUE_MESSAGE}
    return json.dumps([entry], ensure_ascii=False, separators=(",", ":"))


def blocked_error(verdict: SafetyVerdict) -> PipelineError:
    code = verdict.policy_code
    if code is not None and code in PolicyCode:
        return PipelineError(code, POLICY_MESSAGES[PolicyCode(code)])
    return pipeline_error(PipelineErrorCode.CONTENT_BLOCKED)
