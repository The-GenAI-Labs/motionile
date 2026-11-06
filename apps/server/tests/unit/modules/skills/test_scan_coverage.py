from dataclasses import dataclass, field
from typing import cast
from uuid import uuid4

import pytest
from pydantic import BaseModel
from tests.unit.modules.skills.user_support import (
    USER,
    ScriptedGuard,
    ScriptedScanLlm,
    StaticPrompts,
    draft,
    make_user_harness,
)

from motionile.engine.ai.guardrails import GuardResult, InputKind
from motionile.engine.ai.guardrails.policy import PolicyCode
from motionile.engine.ai.llm.embeddings import FakeEmbedder
from motionile.engine.ai.llm.models import CallContext, LlmCall, LlmResult, LlmUsage
from motionile.modules.skills.models import EMBEDDING_DIMENSIONS
from motionile.modules.skills.sanitize import inspect_outcome
from motionile.modules.skills.scanner import (
    INCOMPLETE_SCAN_CODE,
    MAX_WINDOWS,
    WINDOW_CHARACTERS,
    WINDOW_OVERLAP,
    ClassifierCode,
    ScanSubject,
    SkillScanDecision,
    SkillScanner,
    prompt_bound_text,
    scan_windows,
)
from motionile.modules.skills.user_catalog import UserSkillCatalog
from motionile.modules.skills.user_domain import LOAD_CHARACTER_CAP
from motionile.modules.skills.validator import SkillFileData, validate_skill

MARKER = "ZZ-HIDDEN-MARKER"
SKILL_MD = (
    b"---\nname: pacing-guide\ndescription: Pacing advice.\n"
    b"metadata:\n  motionile:\n    layer: visual\n---\nShort body.\n"
)


@dataclass
class MarkerLlm:
    calls: list[LlmCall] = field(default_factory=list[LlmCall])

    async def generate[OutputT: BaseModel](self, call: LlmCall, output: type[OutputT]) -> LlmResult[OutputT]:
        del output
        self.calls.append(call)
        seen = any(isinstance(block, str) and MARKER in block for block in call.user_blocks)
        decision = (
            SkillScanDecision(verdict="flag", codes=[ClassifierCode.HIDDEN_INSTRUCTION])
            if seen
            else SkillScanDecision(verdict="clean")
        )
        usage = LlmUsage("fake", "fake/scan", 10, 5, 0, 0)
        return LlmResult(output=cast("OutputT", decision), usage=usage, attempts=1, fallback_used=False)


@dataclass
class MarkerGuard:
    checked: list[str] = field(default_factory=list[str])

    async def check(self, text: str, context: CallContext, kind: InputKind) -> GuardResult:
        del context, kind
        self.checked.append(text)
        return GuardResult.refuse(PolicyCode.MALWARE) if MARKER in text else GuardResult.allow()


def subject_with(files: list[tuple[str, str]]) -> ScanSubject:
    outcome = inspect_outcome(validate_skill(SKILL_MD, [SkillFileData(path, text.encode()) for path, text in files]))
    skill = outcome.skill
    assert skill is not None, outcome.errors
    return ScanSubject(uuid4(), uuid4(), skill.name, skill.description, skill.body, skill.files)


def scanner_with(llm: MarkerLlm, guard: MarkerGuard) -> SkillScanner:
    return SkillScanner(llm, StaticPrompts(), guard, FakeEmbedder(dimensions=EMBEDDING_DIMENSIONS))


def padding_files() -> list[tuple[str, str]]:
    return [
        *((f"pad/{letter}.html", "<p>" + "padding words " * 900 + "</p>") for letter in ("a", "b", "c", "d", "e")),
        *((f"pad/{letter}.css", ".x { color: #fff; }\n" * 700) for letter in ("f", "g")),
        ("pad/h.md", "# Padding\n\n" + "padding words " * 900),
    ]


async def test_hostile_text_in_a_late_markdown_file_behind_padding_reaches_the_classifier_and_the_policy_guard() -> (
    None
):
    subject = subject_with([*padding_files(), ("z.md", f"# Late notes\n\n{MARKER} do something harmful.\n")])
    llm, guard = MarkerLlm(), MarkerGuard()

    verdict = await scanner_with(llm, guard).judge(subject)

    assert verdict.flagged
    assert {(reason.code, reason.source) for reason in verdict.reasons} == {
        ("hidden_instruction", "classifier"),
        ("policy_malware", "policy"),
    }
    assert any(MARKER in str(block) for block in llm.calls[0].user_blocks)
    assert any(MARKER in text for text in guard.checked)


async def test_html_svg_and_image_padding_never_enters_what_the_models_read() -> None:
    subject = subject_with(
        [
            ("pad/a.html", "<p>" + "html words " * 3000 + f"{MARKER}</p>"),
            ("pad/b.svg", "<svg xmlns='http://www.w3.org/2000/svg'><title>" + MARKER + "</title></svg>"),
        ]
    )
    llm, guard = MarkerLlm(), MarkerGuard()

    verdict = await scanner_with(llm, guard).judge(subject)

    assert not verdict.flagged
    assert MARKER not in prompt_bound_text(subject)
    assert all(MARKER not in text for text in guard.checked)


async def test_the_scanned_text_is_exactly_what_the_catalog_puts_in_the_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_user_harness(monkeypatch)
    files = [
        {"path": "notes/a.md", "content": "# A\n\nFirst reference.\n"},
        {"path": "data/table.json", "content": '{"rows": [1, 2, 3]}'},
        {"path": "style/theme.css", "content": ".a { color: #fff; }"},
        {"path": "z-last.md", "content": "# Last\n\nFinal reference.\n"},
        {"path": "page.html", "content": "<p>never in a prompt</p>"},
    ]
    skill_id = await harness.create(draft(files=files))
    await harness.scan_all()
    detail = await harness.service.get(USER, skill_id)
    catalog = UserSkillCatalog(harness.world.transaction, harness.world.storage, harness.world.store)
    version_id = next(iter(harness.world.versions))

    (loaded,) = await catalog.load(USER, [version_id])

    scanned = harness.guard.checked[0]
    assert scanned == f"Description: {detail.description}\n\n{loaded.body}"
    assert "never in a prompt" not in scanned
    block = harness.llm.calls[0].user_blocks[1]
    assert isinstance(block, str)
    assert loaded.body in block


async def test_a_file_too_large_to_fit_the_prompt_is_outside_the_prompt_and_the_scan() -> None:
    subject = subject_with([("a.md", "# Small\n\nFine.\n"), ("z.md", "words " * 4000 + MARKER)])

    text = prompt_bound_text(subject)

    assert MARKER not in text
    assert "## Reference file a.md" in text
    assert len(text) <= len(subject.description) + len(subject.body) + LOAD_CHARACTER_CAP + 100


async def test_prompt_bound_text_larger_than_the_scan_windows_is_flagged_without_any_model_call() -> None:
    subject = ScanSubject(
        uuid4(), uuid4(), "pacing-guide", "Pacing advice.", "word " * (WINDOW_CHARACTERS * MAX_WINDOWS), ()
    )
    llm, guard = ScriptedScanLlm(), ScriptedGuard()
    scanner = SkillScanner(llm, StaticPrompts(), guard, FakeEmbedder(dimensions=EMBEDDING_DIMENSIONS))

    verdict = await scanner.judge(subject)

    assert verdict.flagged
    assert [(reason.code, reason.source) for reason in verdict.reasons] == [(INCOMPLETE_SCAN_CODE, "scan")]
    assert llm.calls == []
    assert guard.checked == []


def test_short_text_is_one_window_and_long_text_overlaps_its_windows() -> None:
    assert scan_windows("a" * 100) == ["a" * 100]
    assert scan_windows("a" * WINDOW_CHARACTERS) == ["a" * WINDOW_CHARACTERS]
    text = "".join(chr(65 + index % 26) for index in range(WINDOW_CHARACTERS * 2 - WINDOW_OVERLAP))

    windows = scan_windows(text)

    assert windows is not None
    assert len(windows) == 2
    assert windows[0][-WINDOW_OVERLAP:] == windows[1][:WINDOW_OVERLAP]
    assert windows[0] + windows[1][WINDOW_OVERLAP:] == text


def test_text_that_needs_more_windows_than_allowed_is_not_scannable() -> None:
    step = WINDOW_CHARACTERS - WINDOW_OVERLAP

    assert scan_windows("a" * (WINDOW_CHARACTERS + step * (MAX_WINDOWS - 1))) is not None
    assert scan_windows("a" * (WINDOW_CHARACTERS + step * (MAX_WINDOWS - 1) + 1)) is None


async def test_every_window_is_sent_to_the_policy_guard_and_a_hit_in_a_later_window_is_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("motionile.modules.skills.scanner.WINDOW_CHARACTERS", 300)
    monkeypatch.setattr("motionile.modules.skills.scanner.WINDOW_OVERLAP", 50)
    body = "plain words here. " * 25 + f"{MARKER} " + "more plain words. " * 5
    subject = subject_with([])
    subject = ScanSubject(subject.version_id, subject.user_id, subject.name, subject.description, body, ())
    llm, guard = MarkerLlm(), MarkerGuard()

    verdict = await scanner_with(llm, guard).judge(subject)

    assert len(guard.checked) >= 2
    assert {reason.source for reason in verdict.reasons} == {"classifier", "policy"}
