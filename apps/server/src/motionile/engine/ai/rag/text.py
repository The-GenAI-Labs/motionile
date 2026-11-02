import re
from typing import Final

from motionile.engine.ai.prompts.delimit import INVISIBLE
from motionile.engine.ai.rag.document import DocumentBlock
from motionile.engine.ai.rag.errors import ContentTooLarge

BOM_UTF8: Final = b"\xef\xbb\xbf"
BOM_UTF16: Final = (b"\xff\xfe", b"\xfe\xff")
BINARY_CONTROLS: Final = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]")
META_CHARSET: Final = re.compile(rb"""<meta[^>]{0,200}?charset\s*=\s*["']?\s*([A-Za-z0-9_.:-]{1,40})""", re.IGNORECASE)
CHARSET_SCAN_BYTES: Final = 4096
LINE_BREAKS: Final = re.compile(r"\r\n?|\u2028|\u2029|\x85")
HORIZONTAL_SPACE: Final = re.compile(r"[ \t\f\v\xa0]+")


def decode_text(data: bytes) -> str | None:
    try:
        if data.startswith(BOM_UTF8):
            text = data[len(BOM_UTF8) :].decode("utf-8")
        elif data.startswith(BOM_UTF16):
            text = data.decode("utf-16")
        else:
            text = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if BINARY_CONTROLS.search(text) else text


def decode_markup(data: bytes) -> str | None:
    decoded = decode_text(data)
    if decoded is not None:
        return decoded
    if b"\x00" in data:
        return None
    declared = META_CHARSET.search(data[:CHARSET_SCAN_BYTES])
    text = decode_declared(data, declared.group(1)) if declared is not None else None
    if text is None:
        text = data.decode("cp1252", errors="replace")
    return None if BINARY_CONTROLS.search(text) else text


def decode_declared(data: bytes, label: bytes) -> str | None:
    try:
        return data.decode(label.decode("ascii"), errors="replace")
    except (LookupError, UnicodeError):
        return None


def clean_text(text: str) -> str:
    return INVISIBLE.sub("", LINE_BREAKS.sub("\n", text))


def collapse_spaces(text: str) -> str:
    return HORIZONTAL_SPACE.sub(" ", text).strip()


def fit_characters(
    blocks: list[DocumentBlock], max_characters: int, *, truncate: bool
) -> tuple[tuple[DocumentBlock, ...], bool]:
    kept: list[DocumentBlock] = []
    total = 0
    for block in blocks:
        remaining = max_characters - total
        if len(block.text) <= remaining:
            kept.append(block)
            total += len(block.text)
            continue
        if not truncate:
            raise ContentTooLarge("characters")
        if remaining > 0:
            kept.append(
                DocumentBlock(block.kind, block.text[:remaining], block.level, block.language, block.page),
            )
        return tuple(kept), True
    return tuple(kept), False
