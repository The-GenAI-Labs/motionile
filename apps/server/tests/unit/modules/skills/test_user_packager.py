import io
import stat
import zipfile
from collections.abc import Sequence

import pytest

from motionile.engine.skill_archive import read_archive as inspect_archive
from motionile.modules.skills.packager import (
    MAX_ENTRIES,
    SKILL_ARCHIVE_LIMITS,
    ArchiveContents,
    build_archive,
    contents_of,
)
from motionile.modules.skills.sanitize import inspect_outcome
from motionile.modules.skills.validator import SkillFileData, render_skill_md, validate_skill

SKILL_MD = (
    b"---\nname: pacing-guide\ndescription: Pacing advice.\nmetadata:\n  motionile:\n    layer: visual\n---\nbody\n"
)


def archive(entries: Sequence[tuple[str, bytes]], *, attrs: dict[str, int] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for name, data in entries:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            if attrs and name in attrs:
                info.external_attr = attrs[name] << 16
            target.writestr(info, data)
    return buffer.getvalue()


def read_archive(data: bytes) -> ArchiveContents:
    return contents_of(inspect_archive(data, SKILL_ARCHIVE_LIMITS))


def codes(contents: ArchiveContents) -> list[str]:
    return [item.code for item in contents.errors]


def test_skill_md_at_the_root_is_read_with_its_files() -> None:
    contents = read_archive(archive([("SKILL.md", SKILL_MD), ("reference/a.md", b"# a\n")]))

    assert contents.errors == ()
    assert contents.skill_md == SKILL_MD
    assert [item.path for item in contents.files] == ["reference/a.md"]


def test_skill_md_inside_one_top_level_folder_is_read_with_the_folder_removed() -> None:
    contents = read_archive(archive([("pacing-guide/SKILL.md", SKILL_MD), ("pacing-guide/reference/a.md", b"# a\n")]))

    assert contents.errors == ()
    assert [item.path for item in contents.files] == ["reference/a.md"]


@pytest.mark.parametrize(
    "entries",
    [
        [("a/SKILL.md", SKILL_MD), ("b/other.md", b"# b\n")],
        [("notes.md", b"# no skill\n")],
        [],
    ],
)
def test_an_archive_without_a_single_skill_root_is_rejected(entries: list[tuple[str, bytes]]) -> None:
    assert codes(read_archive(archive(entries))) == ["skill_md_missing"]


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("../escape.md", "path_traversal"),
        ("pacing-guide/../../escape.md", "path_traversal"),
        ("/etc/cron.d/x.md", "path_absolute"),
        ("C:/x.md", "path_absolute"),
    ],
)
def test_traversal_and_absolute_entries_are_rejected(name: str, code: str) -> None:
    contents = read_archive(archive([("SKILL.md", SKILL_MD), (name, b"x")]))

    assert code in codes(contents)
    assert contents.skill_md is None


def test_symbolic_links_are_rejected() -> None:
    link = stat.S_IFLNK | 0o777
    contents = read_archive(archive([("SKILL.md", SKILL_MD), ("link.md", b"/etc/passwd")], attrs={"link.md": link}))

    assert codes(contents) == ["symlink_not_allowed"]


def test_special_files_are_rejected() -> None:
    fifo = stat.S_IFIFO | 0o644
    contents = read_archive(archive([("SKILL.md", SKILL_MD), ("pipe.md", b"")], attrs={"pipe.md": fifo}))

    assert codes(contents) == ["symlink_not_allowed"]


def test_regular_files_with_unix_modes_are_accepted() -> None:
    regular = stat.S_IFREG | 0o644
    contents = read_archive(archive([("SKILL.md", SKILL_MD), ("a.md", b"# a\n")], attrs={"a.md": regular}))

    assert contents.errors == ()


def test_too_many_entries_are_rejected_before_anything_is_read() -> None:
    entries = [("SKILL.md", SKILL_MD), *((f"f{index}.md", b"x") for index in range(MAX_ENTRIES))]

    assert codes(read_archive(archive(entries))) == ["too_many_entries"]


def test_a_decompression_bomb_is_stopped_by_the_streaming_size_accounting() -> None:
    bomb = archive([("SKILL.md", SKILL_MD), ("big.md", b"a" * (3 * 1024 * 1024))])

    contents = read_archive(bomb)

    assert len(bomb) < 20_000
    assert codes(contents) == ["archive_too_large"]


def test_a_file_that_compresses_far_too_well_is_flagged_even_below_the_size_limit() -> None:
    contents = read_archive(archive([("SKILL.md", SKILL_MD), ("zeros.md", b"0" * 600_000)]))

    assert codes(contents) == ["suspicious_compression"]


def test_duplicate_entries_after_normalization_are_rejected() -> None:
    data = archive([("SKILL.md", SKILL_MD), ("Notes.md", b"a"), ("notes.md", b"b")])

    assert "duplicate_path" in codes(read_archive(data))


def test_exact_duplicate_entries_are_rejected() -> None:
    with pytest.warns(UserWarning, match="Duplicate name"):
        data = archive([("SKILL.md", SKILL_MD), ("a.md", b"a"), ("a.md", b"b")])

    assert "duplicate_path" in codes(read_archive(data))


def test_nested_archives_are_rejected_by_validation() -> None:
    inner = archive([("x.md", b"x")])
    contents = read_archive(archive([("SKILL.md", SKILL_MD), ("inner.zip", inner)]))
    outcome = validate_skill(contents.skill_md or b"", contents.files)

    assert "nested_archive" in [item.code for item in outcome.errors]


def test_a_scripts_directory_is_rejected_by_validation() -> None:
    contents = read_archive(archive([("SKILL.md", SKILL_MD), ("scripts/run.js", b"1\n")]))
    outcome = validate_skill(contents.skill_md or b"", contents.files)

    assert [item.code for item in outcome.errors] == ["scripts_not_allowed"]


def test_garbage_and_truncated_uploads_are_rejected() -> None:
    assert codes(read_archive(b"this is not a zip")) == ["archive_invalid"]
    assert codes(read_archive(archive([("SKILL.md", SKILL_MD)])[:30])) == ["archive_invalid"]


def test_operating_system_artifacts_are_dropped_with_a_warning() -> None:
    contents = read_archive(
        archive(
            [
                ("pacing-guide/SKILL.md", SKILL_MD),
                ("__MACOSX/pacing-guide/._SKILL.md", b"x"),
                ("pacing-guide/.DS_Store", b"x"),
            ]
        )
    )

    assert contents.errors == ()
    assert [item.code for item in contents.warnings] == ["file_ignored", "file_ignored"]


def test_export_then_import_preserves_the_skill() -> None:
    files = (
        SkillFileData("reference/a.md", b"# a\n"),
        SkillFileData("assets/chart.svg", b"<svg xmlns='http://www.w3.org/2000/svg'><rect/></svg>"),
    )
    original = inspect_outcome(validate_skill(SKILL_MD, files)).skill
    assert original is not None

    exported = build_archive(
        original.name,
        render_skill_md(original.frontmatter, original.body).encode("utf-8"),
        [SkillFileData(item.path, item.data) for item in original.files],
    )
    contents = read_archive(exported)
    restored = inspect_outcome(validate_skill(contents.skill_md or b"", contents.files)).skill

    assert restored is not None
    assert restored.checksum == original.checksum
    assert restored.frontmatter == original.frontmatter
    assert restored.body == original.body
    assert [(item.path, item.data) for item in restored.files] == [(item.path, item.data) for item in original.files]


def test_an_export_is_a_single_top_level_folder_and_is_deterministic() -> None:
    first = build_archive("pacing-guide", SKILL_MD, [SkillFileData("a.md", b"# a\n")])
    second = build_archive("pacing-guide", SKILL_MD, [SkillFileData("a.md", b"# a\n")])

    with zipfile.ZipFile(io.BytesIO(first)) as opened:
        names = opened.namelist()
        modes = {stat.S_IMODE(info.external_attr >> 16) for info in opened.infolist()}

    assert first == second
    assert names == ["pacing-guide/SKILL.md", "pacing-guide/a.md"]
    assert modes == {0o644}


def test_an_upload_larger_than_the_archive_limit_is_refused_unread() -> None:
    oversized = b"PK" + b"\x00" * SKILL_ARCHIVE_LIMITS.max_archive_bytes

    assert codes(read_archive(oversized)) == ["archive_too_large"]
