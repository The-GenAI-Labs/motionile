import io
import stat
import sys
import zipfile
from collections.abc import Sequence

import pytest

from motionile.core.config import get_settings
from motionile.engine.ai.rag.sandboxed import ParseProcessConfig, inspect_archive_in_subprocess
from motionile.modules.safety import parse_process_for
from motionile.modules.skills.packager import SKILL_ARCHIVE_LIMITS, SandboxedArchiveInspector

LIMITED_PLATFORM = sys.platform != "win32"
SKILL_MD = b"---\nname: calm\ndescription: Calm pacing.\nmetadata:\n  motionile:\n    layer: visual\n---\nbody\n"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256))
MEBIBYTE = 1024 * 1024


def process_config(**options: float) -> ParseProcessConfig:
    environment = get_settings().process_environment
    allowed = {"PATH": environment.path, "SYSTEMROOT": environment.system_root}
    return ParseProcessConfig(
        require_limits=LIMITED_PLATFORM,
        environment={name: value for name, value in allowed.items() if value},
        wall_seconds=options.get("wall_seconds", 60.0),
    )


def archive(entries: Sequence[tuple[str, bytes]], *, modes: dict[str, int] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            if modes and name in modes:
                info.external_attr = modes[name] << 16
            target.writestr(info, data)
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


async def test_a_clean_archive_is_inspected_in_the_parser_process() -> None:
    data = archive([("calm/SKILL.md", SKILL_MD), ("calm/assets/a.png", PNG), ("calm/notes.md", b"# n\n")])

    contents = await inspect_archive_in_subprocess(data, limits=SKILL_ARCHIVE_LIMITS, process=process_config())

    assert contents.errors == ()
    assert contents.skill_md == SKILL_MD
    assert [(item.path, item.data) for item in contents.files] == [("assets/a.png", PNG), ("notes.md", b"# n\n")]


async def test_the_module_inspector_uses_the_configured_parser_process() -> None:
    inspector = SandboxedArchiveInspector(parse_process_for(get_settings()))

    contents = await inspector.inspect(archive([("SKILL.md", SKILL_MD)]))

    assert contents.errors == ()
    assert contents.skill_md == SKILL_MD


@pytest.mark.parametrize(
    ("entries", "modes", "code"),
    [
        ([("SKILL.md", SKILL_MD), ("../escape.md", b"x")], None, "path_traversal"),
        (
            [("SKILL.md", SKILL_MD), ("link.md", b"/etc/passwd")],
            {"link.md": stat.S_IFLNK | 0o777},
            "symlink_not_allowed",
        ),
        ([("SKILL.md", SKILL_MD), ("big.md", b"a" * (3 * MEBIBYTE))], None, "archive_too_large"),
        ([("SKILL.md", SKILL_MD), ("zeros.md", b"0" * 600_000)], None, "suspicious_compression"),
        ([("notes.md", b"x")], None, "skill_md_missing"),
    ],
)
async def test_hostile_archives_come_back_as_findings_from_the_parser_process(
    entries: list[tuple[str, bytes]], modes: dict[str, int] | None, code: str
) -> None:
    contents = await inspect_archive_in_subprocess(
        archive(entries, modes=modes), limits=SKILL_ARCHIVE_LIMITS, process=process_config()
    )

    assert code in [item.code for item in contents.errors]
    assert contents.skill_md is None
    assert contents.files == ()


async def test_garbage_is_an_invalid_archive() -> None:
    contents = await inspect_archive_in_subprocess(
        b"PK\x03\x04 truncated", limits=SKILL_ARCHIVE_LIMITS, process=process_config()
    )

    assert [item.code for item in contents.errors] == ["archive_invalid"]


async def test_a_parser_that_cannot_start_is_an_unreadable_archive() -> None:
    broken = ParseProcessConfig(python=sys.executable, require_limits=True, memory_mib=1, wall_seconds=30.0)

    contents = await inspect_archive_in_subprocess(
        archive([("SKILL.md", SKILL_MD)]), limits=SKILL_ARCHIVE_LIMITS, process=broken
    )

    assert [item.code for item in contents.errors] == ["archive_invalid"]


@pytest.mark.parametrize("name", NUL_ENTRY_NAMES)
async def test_an_entry_name_with_a_nul_byte_is_refused_by_the_parser_process(name: str) -> None:
    contents = await inspect_archive_in_subprocess(
        archive_with_raw_names([name]), limits=SKILL_ARCHIVE_LIMITS, process=process_config()
    )

    assert [item.code for item in contents.errors] == ["path_invalid"]
    assert contents.skill_md is None
    assert contents.files == ()
