import re
import zipfile
import zlib
from io import BytesIO
from typing import Final
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring, iterparse

from motionile.engine.ai.rag.document import DocumentBlock, ExtractedDocument, ExtractionLimits
from motionile.engine.ai.rag.errors import ContentTooLarge, ExtractionError, NoExtractableText, UnsupportedContent
from motionile.engine.ai.rag.text import clean_text, collapse_spaces, fit_characters

WORD_NAMESPACE: Final = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DOCUMENT_PART: Final = "word/document.xml"
CONTENT_TYPES_PART: Final = "[Content_Types].xml"
MACRO_PART: Final = "word/vbaProject.bin"
DOCX_MAIN_TYPE: Final = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
MAX_ENTRIES: Final = 2_000
MAX_CONTENT_TYPES_BYTES: Final = 262_144
XML_BYTES_PER_CHARACTER: Final = 40
MIN_XML_BYTES: Final = 262_144
ENCRYPTED_FLAG: Final = 0x1
HEADING_STYLE: Final = re.compile(r"^heading\s*([1-9])$", re.IGNORECASE)
FALSE_VALUES: Final = frozenset({"0", "false", "off", "none"})
MAX_TITLE_CHARACTERS: Final = 300


def qualified(name: str) -> str:
    return f"{{{WORD_NAMESPACE}}}{name}"


P: Final = qualified("p")
R: Final = qualified("r")
T: Final = qualified("t")
TAB: Final = qualified("tab")
BR: Final = qualified("br")
CR: Final = qualified("cr")
P_STYLE: Final = qualified("pStyle")
NUM_PR: Final = qualified("numPr")
VANISH: Final = qualified("vanish")
TBL: Final = qualified("tbl")
TR: Final = qualified("tr")
TC: Final = qualified("tc")
VAL: Final = qualified("val")


def xml_limit(limits: ExtractionLimits) -> int:
    return max(MIN_XML_BYTES, limits.max_characters * XML_BYTES_PER_CHARACTER)


def read_member(archive: zipfile.ZipFile, name: str, cap: int) -> bytes:
    info = archive.getinfo(name)
    if info.flag_bits & ENCRYPTED_FLAG:
        raise UnsupportedContent("encrypted")
    if info.file_size > cap:
        raise ContentTooLarge("expanded_bytes")
    with archive.open(info) as stream:
        content = stream.read(cap + 1)
    if len(content) > cap:
        raise ContentTooLarge("expanded_bytes")
    return content


def check_archive(archive: zipfile.ZipFile) -> None:
    infos = archive.infolist()
    if len(infos) > MAX_ENTRIES:
        raise ContentTooLarge("entries")
    names = [info.filename for info in infos]
    if len(set(names)) != len(names):
        raise UnsupportedContent("duplicate_entries")
    if CONTENT_TYPES_PART not in names or DOCUMENT_PART not in names:
        raise UnsupportedContent("not_a_word_document")
    if MACRO_PART in names:
        raise UnsupportedContent("macro_enabled")


def check_content_types(archive: zipfile.ZipFile) -> None:
    raw = read_member(archive, CONTENT_TYPES_PART, MAX_CONTENT_TYPES_BYTES)
    root = fromstring(raw, forbid_dtd=True)
    overrides = {
        element.get("PartName"): element.get("ContentType")
        for element in root.iter()
        if element.tag.endswith("}Override")
    }
    if overrides.get(f"/{DOCUMENT_PART}") != DOCX_MAIN_TYPE:
        raise UnsupportedContent("not_a_word_document")


def style_level(style: str | None) -> int:
    if style is None:
        return 0
    if style.lower() == "title":
        return 1
    match = HEADING_STYLE.match(style.strip())
    return int(match.group(1)) if match is not None else 0


class WordReader:
    def __init__(self, limits: ExtractionLimits) -> None:
        self.limits = limits
        self.blocks: list[DocumentBlock] = []
        self.characters = 0
        self.text: list[str] = []
        self.style: str | None = None
        self.numbered = False
        self.hidden = False
        self.table_depth = 0
        self.cell: list[str] = []
        self.row: list[str] = []

    def add_block(self, block: DocumentBlock) -> None:
        self.blocks.append(block)
        self.characters += len(block.text)
        if self.characters > self.limits.max_characters and not self.limits.truncate_characters:
            raise ContentTooLarge("characters")

    @property
    def exhausted(self) -> bool:
        return self.characters > self.limits.max_characters

    def finish_paragraph(self) -> None:
        text = collapse_spaces(clean_text("".join(self.text)))
        level = style_level(self.style)
        numbered = self.numbered
        self.text = []
        self.style = None
        self.numbered = False
        if not text:
            return
        if self.table_depth:
            self.cell.append(text)
        elif level:
            self.add_block(DocumentBlock("heading", text[:MAX_TITLE_CHARACTERS], level))
        elif numbered:
            self.add_block(DocumentBlock("list", f"- {text}"))
        else:
            self.add_block(DocumentBlock("paragraph", text))

    def finish_cell(self) -> None:
        self.row.append(" ".join(self.cell))
        self.cell = []

    def finish_row(self) -> None:
        cells = [cell for cell in self.row if cell]
        self.row = []
        if cells:
            self.add_block(DocumentBlock("paragraph", " | ".join(cells)))

    def start(self, element: Element) -> None:
        if element.tag == TBL:
            self.table_depth += 1
        elif element.tag == R:
            self.hidden = False

    def end(self, element: Element) -> None:
        tag = element.tag
        if tag == T and not self.hidden:
            self.text.append(element.text or "")
        elif tag == TAB or tag in (BR, CR):
            self.text.append(" ")
        elif tag == VANISH:
            self.hidden = element.get(VAL, "true").lower() not in FALSE_VALUES
        elif tag == P_STYLE:
            self.style = element.get(VAL)
        elif tag == NUM_PR:
            self.numbered = True
        elif tag == P:
            self.finish_paragraph()
            element.clear()
        elif tag == TC:
            self.finish_cell()
        elif tag == TR:
            self.finish_row()
            element.clear()
        elif tag == TBL:
            self.table_depth = max(0, self.table_depth - 1)


def read_document(raw: bytes, limits: ExtractionLimits) -> list[DocumentBlock]:
    reader = WordReader(limits)
    for event, element in iterparse(BytesIO(raw), events=("start", "end"), forbid_dtd=True):
        if event == "start":
            reader.start(element)
        else:
            reader.end(element)
        if reader.exhausted:
            break
    return reader.blocks


def extract_docx(data: bytes, limits: ExtractionLimits) -> ExtractedDocument:
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            check_archive(archive)
            check_content_types(archive)
            raw = read_member(archive, DOCUMENT_PART, xml_limit(limits))
        blocks = read_document(raw, limits)
    except ExtractionError:
        raise
    except DefusedXmlException:
        raise UnsupportedContent("unsafe_xml") from None
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        zlib.error,
        ParseError,
        ValueError,
        KeyError,
        EOFError,
        OSError,
        RuntimeError,
    ):
        raise UnsupportedContent("corrupt") from None
    fitted, truncated = fit_characters(blocks, limits.max_characters, truncate=limits.truncate_characters)
    if not fitted:
        raise NoExtractableText("docx_without_text")
    title = next((block.text for block in fitted if block.kind == "heading"), None)
    return ExtractedDocument("docx", title, fitted, truncated=truncated)
