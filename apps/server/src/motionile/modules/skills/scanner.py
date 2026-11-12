from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Final, Literal, Protocol, Self
from uuid import UUID

import structlog
from pydantic import Field, StringConstraints, model_validator

from motionile.engine.ai.base import AiModel
from motionile.engine.ai.guardrails import ActivePromptSource, GuardResult, InputKind
from motionile.engine.ai.llm.metadata import CallMetadataKey
from motionile.engine.ai.llm.models import CallContext, Embedder, LlmCall, LlmClient, LlmTask
from motionile.engine.ai.prompts import DataBoundary, delimit, render_active
from motionile.modules.skills.prompt_text import assemble_text, ordered_references
from motionile.modules.skills.scan_rules import RuleHit, blocking_hits, scan_skill
from motionile.modules.skills.validator import ValidatedFile, decode_text

SCAN_PROMPT_KEY: Final = "skills.scan"
SCAN_STAGE: Final = "skills_scan"
SCAN_FIXTURE: Final = "scan/clean"
POLICY_KIND: Final[InputKind] = "storyboard_edit"
WINDOW_CHARACTERS: Final = 30_000
WINDOW_OVERLAP: Final = 2_000
MAX_WINDOWS: Final = 3
INCOMPLETE_SCAN_CODE: Final = "scan_incomplete"
MAX_CLASSIFIER_CODES: Final = 8

logger = structlog.get_logger(__name__)


class ClassifierCode(StrEnum):
    OVERRIDE_SYSTEM = "override_system"
    REVEAL_PROMPT = "reveal_prompt"
    POLICY_CHANGE = "policy_change"
    RENDER_CONTRACT = "render_contract"
    EXFILTRATION = "exfiltration"
    HIDDEN_INSTRUCTION = "hidden_instruction"
    HARMFUL_CONTENT = "harmful_content"


class SkillScanDecision(AiModel):
    verdict: Literal["clean", "flag"]
    codes: Annotated[list[ClassifierCode], Field(max_length=MAX_CLASSIFIER_CODES)] = Field(
        default_factory=list[ClassifierCode]
    )
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""

    @model_validator(mode="after")
    def codes_match_verdict(self) -> Self:
        if self.verdict == "clean" and self.codes:
            raise ValueError("a clean skill carries no codes")
        if self.verdict == "flag" and not self.codes:
            raise ValueError("a flagged skill carries at least one code")
        return self


class TextGuard(Protocol):
    async def check(self, text: str, context: CallContext, kind: InputKind) -> GuardResult: ...


@dataclass(frozen=True, slots=True)
class Reason:
    code: str
    source: str
    path: str | None = None
    blocking: bool = True

    def as_json(self) -> dict[str, str]:
        payload = {"code": self.code, "source": self.source}
        if self.path is not None:
            payload["path"] = self.path
        return payload


@dataclass(frozen=True, slots=True)
class ScanSubject:
    version_id: UUID
    user_id: UUID
    name: str
    description: str
    body: str = field(repr=False)
    files: tuple[ValidatedFile, ...] = field(default=(), repr=False)


@dataclass(frozen=True, slots=True)
class ScanVerdict:
    reasons: tuple[Reason, ...]
    warnings: tuple[Reason, ...]

    @property
    def flagged(self) -> bool:
        return bool(self.reasons)

    def report(self) -> dict[str, object]:
        return {
            "verdict": "flagged" if self.flagged else "passed",
            "reasons": [reason.as_json() for reason in self.reasons],
            "warnings": [reason.as_json() for reason in self.warnings],
        }


def reasons_of(hits: Sequence[RuleHit]) -> tuple[list[Reason], list[Reason]]:
    blocking = [Reason(hit.code.value, "rules", hit.path) for hit in hits if hit.blocking]
    soft = [Reason(hit.code.value, "rules", hit.path, blocking=False) for hit in hits if not hit.blocking]
    return blocking, soft


def prompt_bound_text(subject: ScanSubject) -> str:
    references = [
        (item.path, item.kind, text)
        for item in subject.files
        if item.kind.is_text and (text := decode_text(item.data)) is not None
    ]
    assembled = assemble_text(subject.body, ordered_references(references))
    return f"Description: {subject.description}\n\n{assembled}"


def scan_windows(text: str) -> list[str] | None:
    windows: list[str] = []
    start = 0
    while True:
        windows.append(text[start : start + WINDOW_CHARACTERS])
        if start + WINDOW_CHARACTERS >= len(text):
            return windows
        if len(windows) == MAX_WINDOWS:
            return None
        start += WINDOW_CHARACTERS - WINDOW_OVERLAP


def classifier_blocks(
    subject: ScanSubject, windows: Sequence[str] | None = None, boundary: DataBoundary | None = None
) -> list[str]:
    covered = windows if windows is not None else scan_windows(prompt_bound_text(subject)) or []
    marker = boundary or DataBoundary.new()
    blocks = [delimit("user_skill", window, boundary=marker, attributes={"name": subject.name}) for window in covered]
    return [delimit("context", "", boundary=marker), *blocks]


class SkillScanner:
    def __init__(self, llm: LlmClient, prompts: ActivePromptSource, guard: TextGuard, embedder: Embedder) -> None:
        self._llm = llm
        self._prompts = prompts
        self._guard = guard
        self._embedder = embedder

    @property
    def embedding_model(self) -> str:
        return self._embedder.model

    @property
    def embedding_dimensions(self) -> int:
        return self._embedder.dimensions

    def _context(self, subject: ScanSubject, purpose: str) -> CallContext:
        return CallContext(
            user_id=subject.user_id,
            job_id=None,
            stage=SCAN_STAGE,
            call_key=f"skills.scan:{subject.version_id}:{purpose}",
        )

    def rule_verdict(self, subject: ScanSubject) -> ScanVerdict | None:
        hits = scan_skill(subject.description, subject.body, subject.files)
        if not blocking_hits(hits):
            return None
        blocking, soft = reasons_of(hits)
        return ScanVerdict(tuple(blocking), tuple(soft))

    async def judge(self, subject: ScanSubject) -> ScanVerdict:
        hits = scan_skill(subject.description, subject.body, subject.files)
        blocking, soft = reasons_of(hits)
        if blocking_hits(hits):
            return ScanVerdict(tuple(blocking), tuple(soft))
        windows = scan_windows(prompt_bound_text(subject))
        if windows is None:
            blocking.append(Reason(INCOMPLETE_SCAN_CODE, "scan"))
            return ScanVerdict(tuple(blocking), tuple(soft))
        blocking.extend(await self._classify(subject, windows))
        blocking.extend(await self._policy(subject, windows))
        return ScanVerdict(tuple(blocking), tuple(soft))

    async def _classify(self, subject: ScanSubject, windows: Sequence[str]) -> list[Reason]:
        prompt = await self._prompts.active(SCAN_PROMPT_KEY)
        call = LlmCall(
            task=LlmTask.GUARD,
            context=self._context(subject, "classifier"),
            system_blocks=[render_active(prompt)],
            user_blocks=classifier_blocks(subject, windows),
            metadata={CallMetadataKey.FIXTURE.value: SCAN_FIXTURE},
        )
        result = await self._llm.generate(call, SkillScanDecision)
        if result.output.verdict == "clean":
            return []
        logger.info("skills.scan_classifier_flagged", version_id=str(subject.version_id))
        return [Reason(code.value, "classifier") for code in result.output.codes]

    async def _policy(self, subject: ScanSubject, windows: Sequence[str]) -> list[Reason]:
        for index, window in enumerate(windows):
            context = self._context(subject, "policy" if index == 0 else f"policy:{index}")
            outcome = await self._guard.check(window, context, POLICY_KIND)
            if not outcome.allowed and outcome.code is not None:
                return [Reason(outcome.code.value, "policy")]
        return []

    async def embed(self, subject: ScanSubject) -> list[float]:
        (vector,) = await self._embedder.embed([subject.description], self._context(subject, "embedding"))
        return vector
