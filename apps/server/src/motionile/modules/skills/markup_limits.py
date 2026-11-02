from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from motionile.engine.markup_scan import MarkupLimits, MarkupViolation, scan_markup
from motionile.modules.skills.user_domain import (
    MAX_MARKUP_ATTRIBUTES,
    MAX_MARKUP_BYTES,
    MAX_MARKUP_DEPTH,
    MAX_MARKUP_ELEMENTS,
    FileKind,
)
from motionile.modules.skills.validator import Finding, ValidatedFile

MARKUP_KINDS: Final = frozenset({FileKind.HTML, FileKind.SVG})
LIMITS: Final = MarkupLimits(MAX_MARKUP_ELEMENTS, MAX_MARKUP_DEPTH, MAX_MARKUP_ATTRIBUTES, MAX_MARKUP_ELEMENTS * 2)
VIOLATION_FINDINGS: Final = {
    MarkupViolation.TOO_MANY_ELEMENTS: (
        "reference_too_many_elements",
        f"A reference HTML or SVG file may have at most {MAX_MARKUP_ELEMENTS} elements.",
    ),
    MarkupViolation.TOO_DEEP: (
        "reference_too_deep",
        f"A reference HTML or SVG file may nest elements at most {MAX_MARKUP_DEPTH} levels deep.",
    ),
    MarkupViolation.TOO_MANY_ATTRIBUTES: (
        "reference_too_many_attributes",
        f"An element may have at most {MAX_MARKUP_ATTRIBUTES} attributes in a reference file.",
    ),
}


@dataclass(frozen=True, slots=True)
class MarkupFileReport:
    problem: Finding | None
    elements: int


def too_large(path: str) -> Finding:
    return Finding(
        "reference_too_large", f"A reference HTML or SVG file may have at most {MAX_MARKUP_BYTES} bytes.", path
    )


def oversized_markup(path: str, data: bytes) -> Finding | None:
    return too_large(path) if len(data) > MAX_MARKUP_BYTES else None


def scan_file(path: str, text: str, *, xml: bool) -> MarkupFileReport:
    report = scan_markup(text, LIMITS, xml=xml)
    if report.violation is None:
        return MarkupFileReport(None, report.elements)
    code, message = VIOLATION_FINDINGS[report.violation]
    return MarkupFileReport(Finding(code, message, path), report.elements)


def markup_budget_findings(files: Sequence[ValidatedFile]) -> list[Finding]:
    findings: list[Finding] = []
    total = 0
    for item in files:
        if item.kind not in MARKUP_KINDS:
            continue
        oversized = oversized_markup(item.path, item.data)
        if oversized is not None:
            findings.append(oversized)
            continue
        report = scan_file(item.path, item.data.decode("utf-8", errors="replace"), xml=item.kind is FileKind.SVG)
        total += report.elements
        if report.problem is not None:
            findings.append(report.problem)
    if total > MAX_MARKUP_ELEMENTS and not findings:
        findings.append(
            Finding(
                "reference_too_many_elements",
                f"All reference HTML and SVG files together may have at most {MAX_MARKUP_ELEMENTS} elements.",
            )
        )
    return findings
