import io
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from motionile.engine.ai.rag.sandboxed import ParseProcessConfig, inspect_archive_in_subprocess
from motionile.engine.skill_archive import ArchiveContents as InspectedArchive
from motionile.engine.skill_archive import ArchiveFinding, ArchiveLimits
from motionile.modules.skills.exceptions import SkillValidationTimeoutError
from motionile.modules.skills.user_domain import MAX_FILE_BYTES, MAX_PATH_LENGTH, MAX_TOTAL_BYTES, SKILL_FILE_NAME
from motionile.modules.skills.validator import Finding, SkillFileData

MAX_ENTRIES: Final = 100
FIXED_TIMESTAMP: Final = (1980, 1, 1, 0, 0, 0)
FILE_MODE: Final = 0o100644
SKILL_ARCHIVE_LIMITS: Final = ArchiveLimits(
    max_archive_bytes=MAX_TOTAL_BYTES,
    max_entries=MAX_ENTRIES,
    max_file_bytes=MAX_FILE_BYTES,
    max_total_bytes=MAX_TOTAL_BYTES,
    max_path_length=MAX_PATH_LENGTH,
)


@dataclass(frozen=True, slots=True)
class ArchiveContents:
    skill_md: bytes | None
    files: tuple[SkillFileData, ...]
    errors: tuple[Finding, ...]
    warnings: tuple[Finding, ...]


class ArchiveInspector(Protocol):
    async def inspect(self, data: bytes) -> ArchiveContents: ...


def finding_of(finding: ArchiveFinding) -> Finding:
    return Finding(finding.code, finding.message, finding.path)


def contents_of(inspected: InspectedArchive) -> ArchiveContents:
    return ArchiveContents(
        skill_md=inspected.skill_md,
        files=tuple(SkillFileData(item.path, item.data) for item in inspected.files),
        errors=tuple(finding_of(item) for item in inspected.errors),
        warnings=tuple(finding_of(item) for item in inspected.warnings),
    )


class SandboxedArchiveInspector:
    def __init__(self, process: ParseProcessConfig, limits: ArchiveLimits = SKILL_ARCHIVE_LIMITS) -> None:
        self._process = process
        self._limits = limits

    async def inspect(self, data: bytes) -> ArchiveContents:
        try:
            inspected = await inspect_archive_in_subprocess(data, limits=self._limits, process=self._process)
        except TimeoutError:
            raise SkillValidationTimeoutError from None
        return contents_of(inspected)


def build_archive(folder: str, skill_md: bytes, files: Sequence[SkillFileData]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, data in [(SKILL_FILE_NAME, skill_md), *((item.path, item.data) for item in files)]:
            info = zipfile.ZipInfo(f"{folder}/{path}", date_time=FIXED_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = FILE_MODE << 16
            archive.writestr(info, data)
    return buffer.getvalue()
