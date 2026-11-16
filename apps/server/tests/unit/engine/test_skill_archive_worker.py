import io
import json
import struct
import zipfile
from collections.abc import Sequence

import pytest

from motionile.engine.ai.rag.sandboxed import (
    ARCHIVE_UNREADABLE,
    ArchiveReply,
    ArchiveRequest,
    ParseProcessConfig,
    WireArchiveLimits,
    decode_archive_reply,
    encode_request,
    inspect_archive_in_subprocess,
)
from motionile.engine.parse_worker import EXIT_BAD_REQUEST, EXIT_OK, WorkerArguments, serve
from motionile.engine.skill_archive import ArchiveContents, ArchiveFile, ArchiveLimits, read_archive

ARGUMENTS = WorkerArguments(memory_mib=1024, cpu_seconds=20, open_files=64, require_limits=True)
LIMITS = ArchiveLimits(
    max_archive_bytes=64 * 1024,
    max_entries=10,
    max_file_bytes=32 * 1024,
    max_total_bytes=48 * 1024,
    max_path_length=255,
)
SKILL_MD = b"---\nname: calm\ndescription: Calm pacing.\n---\nbody\n"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256))
MISSING_PYTHON = "/nonexistent/python-that-must-never-start"


def granted(_arguments: WorkerArguments) -> bool:
    return True


def archive(entries: Sequence[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, data in entries:
            target.writestr(name, data)
    return buffer.getvalue()


NUL_ENTRY_NAMES = ["SKILL.md\x00/../../x", "references/a.md\x00.exe"]


def archive_with_raw_names(names: Sequence[str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as target:
        target.writestr("SKILL.md", SKILL_MD)
        for name in names:
            info = zipfile.ZipInfo("placeholder", date_time=(2026, 1, 1, 0, 0, 0))
            info.filename = name
            target.writestr(info, b"x")
    return buffer.getvalue()


def run(data: bytes, limits: ArchiveLimits = LIMITS) -> tuple[int, bytes]:
    request = ArchiveRequest(limits=WireArchiveLimits.of(limits))
    output = io.BytesIO()
    code = serve(ARGUMENTS, io.BytesIO(encode_request(request) + data), output, limiter=granted)
    return code, output.getvalue()


def codes(contents: ArchiveContents) -> list[str]:
    return [item.code for item in contents.errors]


def test_the_worker_inspects_an_archive_and_returns_its_files_including_binary_ones() -> None:
    data = archive([("calm/SKILL.md", SKILL_MD), ("calm/assets/a.png", PNG), ("calm/notes.md", b"# n\n")])

    code, raw = run(data)

    assert code == EXIT_OK
    contents = decode_archive_reply(raw, LIMITS)
    assert contents == read_archive(data, LIMITS)
    assert contents.skill_md == SKILL_MD
    assert contents.files == (ArchiveFile("assets/a.png", PNG), ArchiveFile("notes.md", b"# n\n"))


def test_the_worker_reports_findings_instead_of_crashing_on_bad_archives() -> None:
    for data, expected in (
        (b"not a zip at all", ["archive_invalid"]),
        (archive([("../escape.md", b"x"), ("SKILL.md", SKILL_MD)]), ["path_traversal"]),
        (archive([("notes.md", b"x")]), ["skill_md_missing"]),
        (archive([("SKILL.md", SKILL_MD), ("big.md", b"a" * (40 * 1024))]), ["archive_too_large"]),
    ):
        code, raw = run(data)

        assert code == EXIT_OK
        assert codes(decode_archive_reply(raw, LIMITS)) == expected


def test_an_archive_larger_than_its_limit_is_refused_unread() -> None:
    code, raw = run(b"PK" + b"\x00" * LIMITS.max_archive_bytes)

    assert code == EXIT_OK
    assert codes(decode_archive_reply(raw, LIMITS)) == ["archive_too_large"]


def test_an_unknown_operation_is_a_bad_request() -> None:
    header = json.dumps({"operation": "run_anything", "limits": {}}).encode("utf-8")
    output = io.BytesIO()

    code = serve(ARGUMENTS, io.BytesIO(struct.pack("!I", len(header)) + header), output, limiter=granted)

    assert code == EXIT_BAD_REQUEST
    assert output.getvalue() == b""


def test_a_reply_round_trips_bytes_as_base64() -> None:
    contents = read_archive(archive([("SKILL.md", SKILL_MD), ("a.png", PNG)]), LIMITS)
    raw = ArchiveReply.of(contents).model_dump_json().encode("utf-8")

    assert b"\\u0000" not in raw
    assert decode_archive_reply(raw, LIMITS) == contents


def test_a_malformed_or_oversized_reply_is_treated_as_unreadable() -> None:
    oversized = ArchiveReply.of(
        ArchiveContents(SKILL_MD, (ArchiveFile("a.md", b"x" * (LIMITS.max_total_bytes + 1)),), (), ())
    )

    for raw in (b"{", b'{"skillMd": null}', oversized.model_dump_json().encode("utf-8")):
        assert decode_archive_reply(raw, LIMITS) == ArchiveContents.refused(ARCHIVE_UNREADABLE)


async def test_an_oversized_upload_never_starts_the_parser_process() -> None:
    process = ParseProcessConfig(python=MISSING_PYTHON)

    contents = await inspect_archive_in_subprocess(
        b"x" * (LIMITS.max_archive_bytes + 1), limits=LIMITS, process=process
    )

    assert codes(contents) == ["archive_too_large"]


def test_archive_limits_must_be_positive() -> None:
    with pytest.raises(ValueError, match="positive"):
        ArchiveLimits(max_archive_bytes=0, max_entries=1, max_file_bytes=1, max_total_bytes=1, max_path_length=1)


@pytest.mark.parametrize("name", NUL_ENTRY_NAMES)
def test_an_entry_name_with_a_nul_byte_is_refused_even_though_zipfile_truncates_it(name: str) -> None:
    data = archive_with_raw_names([name])

    with zipfile.ZipFile(io.BytesIO(data)) as source:
        stored = source.infolist()[-1]
    contents = read_archive(data, LIMITS)

    assert "\x00" not in stored.filename
    assert "\x00" in stored.orig_filename
    assert codes(contents) == ["path_invalid"]
    assert contents.skill_md is None
    assert contents.files == ()
