import re
from collections.abc import Collection
from typing import Final

from motionile.engine.ai.rag.document import (
    ALL_FORMATS,
    ContentFormat,
    DocumentBlock,
    ExtractedDocument,
    ExtractionLimits,
)
from motionile.engine.ai.rag.errors import ContentTooLarge, NoExtractableText, UnsupportedContent
from motionile.engine.ai.rag.extract_docx import extract_docx
from motionile.engine.ai.rag.extract_html import extract_html
from motionile.engine.ai.rag.extract_markdown import (
    first_heading,
    looks_like_markdown,
    parse_markdown,
    parse_plain_text,
)
from motionile.engine.ai.rag.extract_pdf import extract_pdf
from motionile.engine.ai.rag.text import BOM_UTF8, decode_markup, decode_text, fit_characters

PDF_MAGIC: Final = b"%PDF-"
ZIP_MAGICS: Final = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
BINARY_MAGICS: Final = (b"#!", b"%!PS", b"{\x5crtf")
LEADING_JUNK: Final = b"\x00\t\n\x0b\x0c\r "
SNIFF_BYTES: Final = 4096
HTML_ROOT: Final = re.compile(r"<!doctype\s+html|<html[\s>]|<head[\s>]|<body[\s>]", re.IGNORECASE)
HTML_TAG: Final = re.compile(
    r"<(?:p|div|span|a|h[1-6]|ul|ol|li|table|tr|td|br|img|section|article|b|i|em|strong)(?:\s[^>]{0,300})?/?>",
    re.IGNORECASE,
)
MIN_FRAGMENT_TAGS: Final = 3
COMPATIBLE: Final[dict[ContentFormat, frozenset[ContentFormat]]] = {
    "html": frozenset({"html"}),
    "pdf": frozenset({"pdf"}),
    "docx": frozenset({"docx"}),
    "markdown": frozenset({"markdown", "text"}),
    "text": frozenset({"markdown", "text"}),
}


def has_magic(data: bytes, magics: tuple[bytes, ...]) -> bool:
    return data.startswith(magics)


def sniff_text_format(text: str) -> ContentFormat:
    head = text[:SNIFF_BYTES].lstrip()
    if HTML_ROOT.search(head):
        return "html"
    if head.startswith("<?xml") or head.lower().startswith("<svg"):
        raise UnsupportedContent("xml")
    if head.startswith("<") and len(HTML_TAG.findall(text[: SNIFF_BYTES * 2])) >= MIN_FRAGMENT_TAGS:
        return "html"
    return "markdown" if looks_like_markdown(text) else "text"


def detect_format(data: bytes) -> ContentFormat:
    if not data.strip(LEADING_JUNK):
        raise UnsupportedContent("empty")
    if data[:SNIFF_BYTES].lstrip(LEADING_JUNK).startswith(PDF_MAGIC):
        return "pdf"
    if has_magic(data, ZIP_MAGICS):
        return "docx"
    stripped = data[len(BOM_UTF8) :] if data.startswith(BOM_UTF8) else data
    if has_magic(stripped, BINARY_MAGICS):
        raise UnsupportedContent("binary")
    text = decode_text(data)
    if text is None:
        head = data[:SNIFF_BYTES].decode("latin-1")
        if b"\x00" not in data and HTML_ROOT.search(head):
            return "html"
        raise UnsupportedContent("binary")
    return sniff_text_format(text)


def check_declared(detected: ContentFormat, declared: ContentFormat | None, allowed: Collection[ContentFormat]) -> None:
    if detected not in allowed:
        raise UnsupportedContent("format_not_allowed")
    if declared is not None and detected not in COMPATIBLE[declared]:
        raise UnsupportedContent("content_mismatch")


def extract_text_document(data: bytes, detected: ContentFormat, limits: ExtractionLimits) -> ExtractedDocument:
    if detected == "html":
        markup = decode_markup(data)
        if markup is None:
            raise UnsupportedContent("binary")
        return extract_html(markup, limits)
    text = decode_text(data)
    if text is None:
        raise UnsupportedContent("binary")
    blocks: list[DocumentBlock] = parse_markdown(text) if detected == "markdown" else parse_plain_text(text)
    fitted, truncated = fit_characters(blocks, limits.max_characters, truncate=limits.truncate_characters)
    if not fitted:
        raise NoExtractableText("empty_document")
    title = first_heading(blocks) if detected == "markdown" else None
    return ExtractedDocument(detected, title, fitted, truncated=truncated)


def extract_document(
    data: bytes,
    *,
    limits: ExtractionLimits,
    allowed: Collection[ContentFormat] = ALL_FORMATS,
    declared: ContentFormat | None = None,
) -> ExtractedDocument:
    if len(data) > limits.max_bytes:
        raise ContentTooLarge("bytes")
    detected = detect_format(data)
    check_declared(detected, declared, allowed)
    if detected == "pdf":
        return extract_pdf(data, limits)
    if detected == "docx":
        return extract_docx(data, limits)
    return extract_text_document(data, detected, limits)
