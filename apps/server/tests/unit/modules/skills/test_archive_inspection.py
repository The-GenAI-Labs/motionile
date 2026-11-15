import asyncio
import io
import zipfile

import pytest
from tests.unit.modules.skills.user_support import CONTEXT, USER, make_user_harness

from motionile.engine.ai.rag.sandboxed import ParseProcessConfig
from motionile.engine.skill_archive import ArchiveContents as InspectedArchive
from motionile.engine.skill_archive import ArchiveFile, ArchiveFinding
from motionile.modules.skills.exceptions import SkillValidationBusyError, SkillValidationTimeoutError
from motionile.modules.skills.packager import ArchiveContents, SandboxedArchiveInspector, contents_of
from motionile.modules.skills.validation_gate import ValidationGate
from motionile.modules.skills.validator import Finding

SKILL_MD = (
    "---\nname: archived-skill\ndescription: Explains kinetic text.\nmetadata:\n  motionile:\n    layer: visual\n---\n"
    "# Pacing\n\nReveal one term at a time.\n"
)


def archive() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as handle:
        handle.writestr("archived-skill/SKILL.md", SKILL_MD)
    return buffer.getvalue()


async def unreadable(data: bytes) -> ArchiveContents:
    del data
    return ArchiveContents(None, (), (Finding("archive_invalid", "The archive could not be inspected."),), ())


async def test_validation_and_import_hand_the_archive_to_the_inspector_after_the_scan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = make_user_harness(monkeypatch)
    data = archive()

    report = await harness.service.validate_archive(USER, data)
    imported = await harness.service.import_archive(USER, data, CONTEXT)

    assert report.valid is True
    assert imported.skill.slug == "archived-skill"
    assert harness.archives.inspected == [len(data), len(data)]
    assert harness.screen.archives == [(USER, len(data)), (USER, len(data))]


async def test_an_archive_the_parser_could_not_read_is_reported_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = make_user_harness(monkeypatch)
    monkeypatch.setattr(harness.archives, "inspect", unreadable)

    report = await harness.service.validate_archive(USER, archive())

    assert report.valid is False
    assert [item.code for item in report.errors] == ["archive_invalid"]
    assert harness.world.versions == {}


def test_engine_findings_and_files_become_module_values() -> None:
    inspected = InspectedArchive(
        b"md", (ArchiveFile("a.md", b"x"),), (ArchiveFinding("path_traversal", "no", "../a"),), ()
    )

    contents = contents_of(inspected)

    assert contents.skill_md == b"md"
    assert [(item.path, item.data) for item in contents.files] == [("a.md", b"x")]
    assert contents.errors == (Finding("path_traversal", "no", "../a"),)


async def test_a_parser_wall_clock_timeout_is_a_validation_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(*_arguments: object, **_options: object) -> InspectedArchive:
        raise TimeoutError

    monkeypatch.setattr("motionile.modules.skills.packager.inspect_archive_in_subprocess", slow)

    with pytest.raises(SkillValidationTimeoutError):
        await SandboxedArchiveInspector(ParseProcessConfig()).inspect(archive())


async def test_the_gate_limits_concurrent_inspections_to_its_slots() -> None:
    gate = ValidationGate(slots=1, timeout_seconds=0.05)
    release = asyncio.Event()

    async def held() -> str:
        await release.wait()
        return "done"

    first = asyncio.create_task(gate.limit(held))
    await asyncio.sleep(0)
    with pytest.raises(SkillValidationBusyError):
        await gate.limit(held)
    release.set()

    assert await first == "done"
    assert await gate.limit(held) == "done"
