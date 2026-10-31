import zipfile
from collections.abc import Mapping, Sequence
from io import BytesIO

from pypdf import PdfWriter

from motionile.engine.ai.rag import ExtractionLimits

WORD_NAMESPACE = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
DOCX_MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="xml" ContentType="application/xml"/>'
    f'<Override PartName="/word/document.xml" ContentType="{DOCX_MAIN_TYPE}"/>'
    "</Types>"
)
ROOT_RELATIONSHIPS = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)

LIMITS = ExtractionLimits(max_bytes=5_000_000, max_pages=50, max_characters=100_000)


def limits(
    *, max_bytes: int = 5_000_000, max_pages: int = 50, max_characters: int = 100_000, truncate: bool = False
) -> ExtractionLimits:
    return ExtractionLimits(max_bytes, max_pages, max_characters, truncate)


def pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(pages: Sequence[Sequence[str]], *, title: str | None = None) -> bytes:
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    page_ids = [4 + 2 * index for index in range(len(pages))]
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode()
    for page_id, lines in zip(page_ids, pages, strict=True):
        content_id = page_id + 1
        operations = ["BT", "/F1 12 Tf", "72 720 Td", "14 TL"]
        operations.extend(f"({pdf_escape(line)}) Tj T*" for line in lines)
        operations.append("ET")
        stream = "\n".join(operations).encode("latin-1")
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content_id} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>"
        ).encode()
        objects[content_id] = f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
    trailer_extra = ""
    if title is not None:
        info_id = max(objects) + 1
        objects[info_id] = f"<< /Title ({pdf_escape(title)}) >>".encode("latin-1")
        trailer_extra = f" /Info {info_id} 0 R"
    output = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for object_id in sorted(objects):
        offsets[object_id] = len(output)
        output += f"{object_id} 0 obj\n".encode() + objects[object_id] + b"\nendobj\n"
    xref_position = len(output)
    size = max(objects) + 1
    output += f"xref\n0 {size}\n".encode() + b"0000000000 65535 f \n"
    for object_id in range(1, size):
        output += f"{offsets[object_id]:010d} 00000 n \n".encode()
    output += f"trailer\n<< /Size {size} /Root 1 0 R{trailer_extra} >>\nstartxref\n{xref_position}\n%%EOF\n".encode()
    return bytes(output)


def encrypted_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(612, 792)
    writer.encrypt("owner-secret", "user-secret")
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def word_paragraph(text: str, style: str | None = None, *, numbered: bool = False, hidden: bool = False) -> str:
    properties = ""
    if style is not None:
        properties += f'<w:pStyle w:val="{style}"/>'
    if numbered:
        properties += '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>'
    run_properties = "<w:rPr><w:vanish/></w:rPr>" if hidden else ""
    ppr = f"<w:pPr>{properties}</w:pPr>" if properties else ""
    return f"<w:p>{ppr}<w:r>{run_properties}<w:t>{text}</w:t></w:r></w:p>"


def word_table(rows: Sequence[Sequence[str]]) -> str:
    body = "".join(
        "<w:tr>" + "".join(f"<w:tc>{word_paragraph(cell)}</w:tc>" for cell in row) + "</w:tr>" for row in rows
    )
    return f"<w:tbl>{body}</w:tbl>"


def word_document(body: str, *, prolog: str = "") -> bytes:
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>{prolog}<w:document xmlns:w="{WORD_NAMESPACE}"><w:body>{body}</w:body>'
        "</w:document>"
    ).encode()


def zip_bytes(entries: Mapping[str, bytes], *, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def build_docx(body: str, *, prolog: str = "", extra: Mapping[str, bytes] | None = None) -> bytes:
    entries: dict[str, bytes] = {
        "[Content_Types].xml": CONTENT_TYPES.encode(),
        "_rels/.rels": ROOT_RELATIONSHIPS.encode(),
        "word/document.xml": word_document(body, prolog=prolog),
    }
    entries.update(extra or {})
    return zip_bytes(entries)


def html_page(body: str, *, title: str = "Sample page", head_extra: str = "") -> bytes:
    return (
        f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{title}</title>{head_extra}</head>"
        f"<body>{body}</body></html>"
    ).encode()


LONG_PARAGRAPH = (
    "Tides are caused mostly by the gravitational pull of the Moon on the oceans of the Earth, "
    "and the Sun adds a smaller pull that changes the height of the water through the month. "
    "Because the Earth rotates, most coastlines see two high tides and two low tides each day."
)
