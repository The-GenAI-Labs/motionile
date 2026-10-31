import io
import re
from typing import Final

from PIL import Image, UnidentifiedImageError

from motionile.engine.ai.scenes.svg_assets import SvgChecker
from motionile.engine.render.sanitize import sanitize_composition
from motionile.engine.render.sanitize_css import CssScan, clean_stylesheet
from motionile.modules.skills.user_domain import MAX_IMAGE_PIXELS, FileKind
from motionile.modules.skills.validator import (
    Finding,
    ValidatedFile,
    ValidationOutcome,
    decode_text,
)

SCRIPT_TAG: Final = re.compile(r"<\s*/?\s*script\b", re.IGNORECASE)
IMAGE_FORMATS: Final = {FileKind.PNG: "PNG", FileKind.JPEG: "JPEG", FileKind.WEBP: "WEBP"}
MAX_SANITIZER_FINDINGS: Final = 5


def html_findings(path: str, text: str) -> list[Finding]:
    findings: list[Finding] = []
    if SCRIPT_TAG.search(text) is not None:
        findings.append(Finding("html_script", "Reference HTML must not contain <script> elements.", path))
    result = sanitize_composition(text)
    findings.extend(
        Finding("html_unsafe", f"Reference HTML is not allowed: {issue.message}", path)
        for issue in result.errors[:MAX_SANITIZER_FINDINGS]
    )
    return findings


def svg_findings(path: str, text: str) -> list[Finding]:
    problems = SvgChecker(path).run(text)
    return [Finding("svg_unsafe", problem.message, path) for problem in problems[:MAX_SANITIZER_FINDINGS]]


def css_findings(path: str, text: str) -> list[Finding]:
    scan = CssScan()
    clean_stylesheet(text, scan)
    return [
        Finding("css_unsafe", f"Reference CSS is not allowed: {problem.message}", path)
        for problem in scan.problems[:MAX_SANITIZER_FINDINGS]
    ]


def image_findings(path: str, kind: FileKind, data: bytes) -> list[Finding]:
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != IMAGE_FORMATS[kind]:
                return [Finding("image_invalid", "The image format does not match its extension.", path)]
            width, height = image.size
            if width * height > MAX_IMAGE_PIXELS:
                return [Finding("image_too_large", f"An image may have at most {MAX_IMAGE_PIXELS} pixels.", path)]
            image.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return [Finding("image_invalid", "The image cannot be decoded.", path)]
    return []


def file_findings(item: ValidatedFile) -> list[Finding]:
    if not item.kind.is_text:
        return image_findings(item.path, item.kind, item.data)
    text = decode_text(item.data)
    if text is None:
        return [Finding("file_content_mismatch", "The file is not valid UTF-8 text.", item.path)]
    if item.kind is FileKind.HTML:
        return html_findings(item.path, text)
    if item.kind is FileKind.SVG:
        return svg_findings(item.path, text)
    if item.kind is FileKind.CSS:
        return css_findings(item.path, text)
    return []


def inspect_outcome(outcome: ValidationOutcome) -> ValidationOutcome:
    if outcome.skill is None:
        return outcome
    errors = [finding for item in outcome.skill.files for finding in file_findings(item)]
    if not errors:
        return outcome
    return ValidationOutcome((*outcome.errors, *errors), outcome.warnings, None)
