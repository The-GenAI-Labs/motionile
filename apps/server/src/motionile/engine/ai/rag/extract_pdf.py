import re
from io import BytesIO
from typing import Final

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from motionile.engine.ai.rag.document import DocumentBlock, ExtractedDocument, ExtractionLimits
from motionile.engine.ai.rag.errors import ContentTooLarge, ExtractionError, NoExtractableText, UnsupportedContent
from motionile.engine.ai.rag.text import clean_text, collapse_spaces, fit_characters

HYPHEN_BREAK: Final = re.compile(r"(?<=[a-z])-\n(?=[a-z])")
PARAGRAPH_BREAK: Final = re.compile(r"\n[ \t]*\n+")
MAX_TITLE_CHARACTERS: Final = 300


def page_paragraphs(raw: str) -> list[str]:
    text = HYPHEN_BREAK.sub("", clean_text(raw))
    paragraphs: list[str] = []
    for chunk in PARAGRAPH_BREAK.split(text):
        joined = collapse_spaces(chunk.replace("\n", " "))
        if joined:
            paragraphs.append(joined)
    return paragraphs


def read_title(reader: PdfReader) -> str | None:
    metadata = reader.metadata
    title = metadata.title if metadata is not None else None
    cleaned = collapse_spaces(clean_text(title))[:MAX_TITLE_CHARACTERS] if isinstance(title, str) else ""
    return cleaned or None


def open_reader(data: bytes) -> PdfReader:
    reader = PdfReader(BytesIO(data), strict=False)
    if reader.is_encrypted:
        raise UnsupportedContent("encrypted")
    return reader


def collect_blocks(reader: PdfReader, limits: ExtractionLimits) -> tuple[list[DocumentBlock], int]:
    page_count = len(reader.pages)
    if page_count > limits.max_pages:
        raise ContentTooLarge("pages")
    blocks: list[DocumentBlock] = []
    characters = 0
    for number, page in enumerate(reader.pages, start=1):
        for paragraph in page_paragraphs(page.extract_text()):
            blocks.append(DocumentBlock("paragraph", paragraph, page=number))
            characters += len(paragraph)
        if characters > limits.max_characters and not limits.truncate_characters:
            raise ContentTooLarge("characters")
        if characters > limits.max_characters:
            break
    return blocks, page_count


def extract_pdf(data: bytes, limits: ExtractionLimits) -> ExtractedDocument:
    try:
        reader = open_reader(data)
        blocks, page_count = collect_blocks(reader, limits)
        title = read_title(reader)
    except ExtractionError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError, RecursionError):
        raise UnsupportedContent("corrupt") from None
    fitted, truncated = fit_characters(blocks, limits.max_characters, truncate=limits.truncate_characters)
    if not fitted:
        raise NoExtractableText("pdf_without_text")
    return ExtractedDocument("pdf", title, fitted, page_count=page_count, truncated=truncated)
