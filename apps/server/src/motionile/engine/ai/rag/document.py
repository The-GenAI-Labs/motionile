from dataclasses import dataclass
from typing import Final, Literal

type ContentFormat = Literal["html", "pdf", "docx", "markdown", "text"]
type BlockKind = Literal["heading", "paragraph", "list", "code"]

ALL_FORMATS: Final[frozenset[ContentFormat]] = frozenset({"html", "pdf", "docx", "markdown", "text"})
MAX_HEADING_LEVEL: Final = 6


@dataclass(frozen=True, slots=True)
class DocumentBlock:
    kind: BlockKind
    text: str
    level: int = 0
    language: str | None = None
    page: int | None = None

    def rendered(self) -> str:
        if self.kind == "heading":
            return f"{'#' * max(1, min(self.level, MAX_HEADING_LEVEL))} {self.text}"
        if self.kind == "code":
            return f"```{self.language or ''}\n{self.text}\n```"
        return self.text


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    format: ContentFormat
    title: str | None
    blocks: tuple[DocumentBlock, ...]
    page_count: int | None = None
    truncated: bool = False

    @property
    def character_count(self) -> int:
        return sum(len(block.text) for block in self.blocks)

    def text(self) -> str:
        return "\n\n".join(block.rendered() for block in self.blocks)


@dataclass(frozen=True, slots=True)
class ExtractionLimits:
    max_bytes: int
    max_pages: int
    max_characters: int
    truncate_characters: bool = False

    def __post_init__(self) -> None:
        if min(self.max_bytes, self.max_pages, self.max_characters) < 1:
            raise ValueError("extraction limits must be positive")
