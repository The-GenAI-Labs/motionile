from typing import Literal

type LimitName = Literal["bytes", "pages", "characters", "expanded_bytes", "entries", "elements", "depth", "attributes"]


class ExtractionError(Exception):
    code = "extraction_failed"

    def __init__(self, reason: str) -> None:
        super().__init__(f"{self.code}: {reason}")
        self.reason = reason


class UnsupportedContent(ExtractionError):  # noqa: N818
    code = "unsupported_content"


class ContentTooLarge(ExtractionError):  # noqa: N818
    code = "content_too_large"

    def __init__(self, limit: LimitName) -> None:
        super().__init__(limit)
        self.limit: LimitName = limit


class LoginWallDetected(ExtractionError):  # noqa: N818
    code = "login_wall"


class NoExtractableText(ExtractionError):  # noqa: N818
    code = "no_extractable_text"
