from typing import Final

from motionile.engine.ai.rag.errors import ContentTooLarge, LimitName
from motionile.engine.markup_scan import MarkupLimits, MarkupViolation, scan_markup

MAX_HTML_BYTES: Final = 1_048_576
HTML_LIMITS: Final = MarkupLimits(max_elements=20_000, max_depth=200, max_attributes=100, max_tags=50_000)
VIOLATION_LIMITS: Final[dict[MarkupViolation, LimitName]] = {
    MarkupViolation.TOO_MANY_ELEMENTS: "elements",
    MarkupViolation.TOO_DEEP: "depth",
    MarkupViolation.TOO_MANY_ATTRIBUTES: "attributes",
}


def guard_html(markup: str) -> None:
    if len(markup) > MAX_HTML_BYTES:
        raise ContentTooLarge("bytes")
    violation = scan_markup(markup, HTML_LIMITS).violation
    if violation is not None:
        raise ContentTooLarge(VIOLATION_LIMITS[violation])
