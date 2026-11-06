import io
import json
import struct
import subprocess
import sys
import zipfile
import zlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from tests.unit.engine.ai.rag.documents import (
    CONTENT_TYPES,
    ROOT_RELATIONSHIPS,
    build_docx,
    build_pdf,
    word_document,
    word_paragraph,
    zip_bytes,
)

from motionile.core.config import get_settings
from motionile.engine.ai.rag import (
    ContentTooLarge,
    ExtractionError,
    ExtractionLimits,
    UnsupportedContent,
)
from motionile.engine.ai.rag.sandboxed import ParseProcessConfig, extract_in_subprocess

LIMITED_PLATFORM = sys.platform != "win32"
LIMITS = ExtractionLimits(max_bytes=8_000_000, max_pages=20, max_characters=10_000)
MEBIBYTE = 1024 * 1024
BOMB_MEBIBYTES = 256
DOCUMENT_CLOSING = b"</w:body></w:document>"
CENTRAL_DIRECTORY_SIGNATURE = b"PK\x01\x02"
LIMIT_PROBE = """
import json, os, sys
from motionile.engine.parse_worker import WorkerArguments, apply_process_limits
applied = apply_process_limits(WorkerArguments(memory_mib=512, cpu_seconds=5, open_files=32, require_limits=True))
results = {"applied": applied}
try:
    with open(sys.argv[1], "w") as handle:
        handle.write("x")
        handle.flush()
    results["write"] = "allowed"
except OSError:
    results["write"] = "refused"
try:
    child = os.fork()
    if child == 0:
        os._exit(0)
    os.waitpid(child, 0)
    results["fork"] = "allowed"
except OSError:
    results["fork"] = "refused"
try:
    block = bytearray(1024 * 1024 * 1024)
    results["memory"] = "allowed"
except MemoryError:
    results["memory"] = "refused"
print(json.dumps(results))
"""


def process_config(**options: float) -> ParseProcessConfig:
    environment = get_settings().process_environment
    allowed = {"PATH": environment.path, "SYSTEMROOT": environment.system_root}
    return ParseProcessConfig(
        require_limits=LIMITED_PLATFORM,
        environment={name: value for name, value in allowed.items() if value},
        wall_seconds=options.get("wall_seconds", 60.0),
    )


def zero_stream(mebibytes: int) -> Iterator[bytes]:
    block = b" " * MEBIBYTE
    for _ in range(mebibytes):
        yield block


def deflated(chunks: Iterator[bytes]) -> bytes:
    compressor = zlib.compressobj(9)
    return b"".join(compressor.compress(chunk) for chunk in chunks) + compressor.flush()


def pdf_with_objects(objects: dict[int, bytes], root: int = 1) -> bytes:
    output = bytearray(b"%PDF-1.7\n")
    offsets: dict[int, int] = {}
    for object_id in sorted(objects):
        offsets[object_id] = len(output)
        output += f"{object_id} 0 obj\n".encode() + objects[object_id] + b"\nendobj\n"
    xref = len(output)
    size = max(objects) + 1
    output += f"xref\n0 {size}\n".encode() + b"0000000000 65535 f \n"
    for object_id in range(1, size):
        output += f"{offsets.get(object_id, 0):010d} 00000 n \n".encode()
    output += f"trailer\n<< /Size {size} /Root {root} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(output)


def single_page(contents: bytes) -> dict[int, bytes]:
    return {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        4: contents,
        5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }


def flate_bomb_pdf() -> bytes:
    stream = deflated(zero_stream(BOMB_MEBIBYTES))
    contents = f"<< /Length {len(stream)} /Filter /FlateDecode >>\nstream\n".encode() + stream + b"\nendstream"
    return pdf_with_objects(single_page(contents))


def deeply_nested_pdf() -> bytes:
    depth = 200_000
    contents = b"<< /Length 0 >>\nstream\n\nendstream"
    objects = single_page(contents)
    objects[6] = b"[" * depth + b"]" * depth
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R /Nested 6 0 R >>"
    return pdf_with_objects(objects)


def cyclic_page_tree_pdf() -> bytes:
    return pdf_with_objects(
        {
            1: b"<< /Type /Catalog /Pages 2 0 R >>",
            2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            3: b"<< /Type /Pages /Parent 2 0 R /Kids [2 0 R 3 0 R] /Count 1 >>",
        }
    )


def billion_laughs_docx() -> bytes:
    entities = '<!ENTITY lol "lol">' + "".join(
        f'<!ENTITY lol{level} "{f"&lol{level - 1};" * 10 if level > 1 else "&lol;" * 10}">' for level in range(1, 10)
    )
    return build_docx(word_paragraph("&lol9;"), prolog=f"<!DOCTYPE w:document [{entities}]>")


def office_parts() -> dict[str, bytes]:
    return {"[Content_Types].xml": CONTENT_TYPES.encode(), "_rels/.rels": ROOT_RELATIONSHIPS.encode()}


def bomb_docx() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in office_parts().items():
            archive.writestr(name, content)
        with archive.open("word/document.xml", "w") as member:
            member.write(word_document("")[: -len(DOCUMENT_CLOSING)])
            for chunk in zero_stream(BOMB_MEBIBYTES):
                member.write(chunk)
    return buffer.getvalue()


def central_entry(data: bytes, name: bytes) -> int:
    position = 0
    while True:
        entry = data.find(CENTRAL_DIRECTORY_SIGNATURE, position)
        assert entry >= 0
        (name_length,) = struct.unpack_from("<H", data, entry + 28)
        if data[entry + 46 : entry + 46 + name_length] == name:
            return entry
        position = entry + 4


def lying_size_docx() -> bytes:
    members = {**office_parts(), "word/document.xml": word_document(word_paragraph("y" * 2_000_000))}
    data = bytearray(zip_bytes(members))
    entry = central_entry(bytes(data), b"word/document.xml")
    struct.pack_into("<I", data, entry + 24, 100)
    (local,) = struct.unpack_from("<I", data, entry + 42)
    struct.pack_into("<I", data, local + 22, 100)
    return bytes(data)


def crowded_zip() -> bytes:
    return zip_bytes({f"part-{index}.xml": b"" for index in range(5_000)})


async def test_a_valid_pdf_is_extracted_in_the_sandbox() -> None:
    document = await extract_in_subprocess(
        build_pdf([["Hello from page one"]]), limits=LIMITS, process=process_config()
    )

    assert document.format == "pdf"
    assert document.page_count == 1
    assert "Hello from page one" in document.text()


async def test_a_valid_docx_is_extracted_in_the_sandbox() -> None:
    document = await extract_in_subprocess(
        build_docx(word_paragraph("Chapter", "Heading1") + word_paragraph("Body text")),
        limits=LIMITS,
        process=process_config(),
        allowed={"docx"},
        declared="docx",
    )

    assert [block.text for block in document.blocks] == ["Chapter", "Body text"]


@pytest.mark.slow
async def test_a_flate_bomb_pdf_is_rejected_and_the_parent_survives() -> None:
    with pytest.raises(ExtractionError):
        await extract_in_subprocess(flate_bomb_pdf(), limits=LIMITS, process=process_config())


async def test_a_deeply_nested_pdf_is_rejected() -> None:
    with pytest.raises(ExtractionError):
        await extract_in_subprocess(deeply_nested_pdf(), limits=LIMITS, process=process_config())


async def test_a_cyclic_page_tree_is_rejected() -> None:
    with pytest.raises(ExtractionError):
        await extract_in_subprocess(cyclic_page_tree_pdf(), limits=LIMITS, process=process_config())


async def test_entity_expansion_in_a_docx_is_refused() -> None:
    with pytest.raises(UnsupportedContent) as raised:
        await extract_in_subprocess(billion_laughs_docx(), limits=LIMITS, process=process_config())

    assert raised.value.reason == "unsafe_xml"


@pytest.mark.slow
async def test_a_zip_bomb_docx_stops_at_the_expansion_cap() -> None:
    with pytest.raises(ContentTooLarge) as raised:
        await extract_in_subprocess(bomb_docx(), limits=LIMITS, process=process_config())

    assert raised.value.limit == "expanded_bytes"


async def test_a_docx_that_lies_about_its_sizes_is_rejected() -> None:
    with pytest.raises(ExtractionError):
        await extract_in_subprocess(lying_size_docx(), limits=LIMITS, process=process_config())


async def test_an_archive_with_too_many_entries_is_rejected() -> None:
    with pytest.raises(ContentTooLarge) as raised:
        await extract_in_subprocess(crowded_zip(), limits=LIMITS, process=process_config())

    assert raised.value.limit == "entries"


async def test_the_wall_clock_limit_kills_a_slow_worker() -> None:
    with pytest.raises(TimeoutError):
        await extract_in_subprocess(build_pdf([["slow"]]), limits=LIMITS, process=process_config(wall_seconds=0.001))


async def test_a_worker_that_cannot_start_is_a_parser_failure() -> None:
    environment = process_config().environment
    broken = ParseProcessConfig(python=sys.executable, require_limits=True, environment=environment)
    if LIMITED_PLATFORM:
        broken = ParseProcessConfig(python=sys.executable, memory_mib=1, environment=environment)

    with pytest.raises(UnsupportedContent) as raised:
        await extract_in_subprocess(b"plain words", limits=LIMITS, process=broken)

    assert raised.value.reason == "parser_failed"


def running_as_root() -> bool:
    if sys.platform == "win32":
        return False
    import os  # noqa: PLC0415

    return os.geteuid() == 0


@pytest.mark.skipif(not LIMITED_PLATFORM, reason="resource limits exist only on POSIX")
@pytest.mark.skipif(running_as_root(), reason="root ignores RLIMIT_NPROC")
def test_the_worker_limits_block_files_forks_and_large_allocations(tmp_path: Path) -> None:
    environment = dict(process_config().environment)
    target = tmp_path / "written.txt"

    completed = subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-B", "-c", LIMIT_PROBE, str(target)],
        capture_output=True,
        env=environment,
        timeout=60,
        check=True,
    )

    assert json.loads(completed.stdout) == {
        "applied": True,
        "write": "refused",
        "fork": "refused",
        "memory": "refused",
    }
    assert not target.exists() or target.stat().st_size == 0
