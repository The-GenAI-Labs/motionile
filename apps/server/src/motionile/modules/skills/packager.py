import io
import stat
import unicodedata
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from motionile.modules.skills.user_domain import MAX_FILE_BYTES, MAX_TOTAL_BYTES, SKILL_FILE_NAME
from motionile.modules.skills.validator import (
    Finding,
    SkillFileData,
    is_ignored_path,
    path_problem,
)

MAX_ENTRIES: Final = 100
CHUNK_BYTES: Final = 64 * 1024
MAX_RATIO: Final = 100
RATIO_FLOOR_BYTES: Final = 256 * 1024
FIXED_TIMESTAMP: Final = (1980, 1, 1, 0, 0, 0)
FILE_MODE: Final = 0o100644
ALLOWED_COMPRESSION: Final = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
ENCRYPTED_FLAG: Final = 0x1
MAX_FINDINGS: Final = 10


@dataclass(frozen=True, slots=True)
class ArchiveContents:
    skill_md: bytes | None
    files: tuple[SkillFileData, ...]
    errors: tuple[Finding, ...]
    warnings: tuple[Finding, ...]


@dataclass(frozen=True, slots=True)
class Entry:
    info: zipfile.ZipInfo
    name: str


def entry_problems(info: zipfile.ZipInfo) -> Finding | None:
    name = info.filename
    mode = info.external_attr >> 16
    if "\x00" in name:
        return Finding("path_invalid", "An archive entry has an invalid name.")
    if stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR}:
        return Finding("symlink_not_allowed", "Links and special files are not allowed in an archive.", name)
    if info.flag_bits & ENCRYPTED_FLAG:
        return Finding("archive_encrypted", "Encrypted archives are not supported.", name)
    if info.compress_type not in ALLOWED_COMPRESSION:
        return Finding("archive_invalid", "The archive uses an unsupported compression method.", name)
    return path_problem(name.rstrip("/")) if name.rstrip("/") else Finding("path_invalid", "An entry has no name.")


def folded(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def structural_errors(entries: Sequence[zipfile.ZipInfo]) -> list[Finding]:
    errors: list[Finding] = []
    seen: dict[str, str] = {}
    for info in entries:
        problem = entry_problems(info)
        if problem is not None:
            errors.append(problem)
            continue
        key = folded(info.filename.rstrip("/"))
        if key in seen:
            errors.append(
                Finding("duplicate_path", f"The entry repeats {seen[key]} after normalization.", info.filename)
            )
        else:
            seen[key] = info.filename
    return errors


def common_prefix(names: Sequence[str]) -> str | None:
    if SKILL_FILE_NAME in names:
        return ""
    tops = {name.split("/", 1)[0] for name in names if "/" in name}
    if len(tops) == 1 and all("/" in name for name in names):
        (top,) = tops
        if f"{top}/{SKILL_FILE_NAME}" in names:
            return f"{top}/"
    return None


def read_limited(archive: zipfile.ZipFile, info: zipfile.ZipInfo, budget: int) -> bytes | Finding:
    collected = bytearray()
    limit = min(MAX_FILE_BYTES, budget)
    try:
        with archive.open(info) as stream:
            while chunk := stream.read(CHUNK_BYTES):
                collected.extend(chunk)
                if len(collected) > limit:
                    return Finding(
                        "archive_too_large", "The archive expands to more than the allowed size.", info.filename
                    )
    except (zipfile.BadZipFile, RuntimeError, EOFError, OSError, NotImplementedError):
        return Finding("archive_invalid", "An archive entry could not be read.", info.filename)
    if len(collected) > RATIO_FLOOR_BYTES and len(collected) > MAX_RATIO * max(info.compress_size, 1):
        return Finding("suspicious_compression", "An archive entry has a suspicious compression ratio.", info.filename)
    return bytes(collected)


def load_entries(
    archive: zipfile.ZipFile, entries: Sequence[Entry], size: int
) -> tuple[dict[str, bytes], list[Finding]]:
    contents: dict[str, bytes] = {}
    errors: list[Finding] = []
    total = 0
    for entry in entries:
        result = read_limited(archive, entry.info, MAX_TOTAL_BYTES - total)
        if isinstance(result, Finding):
            errors.append(result)
            break
        total += len(result)
        contents[entry.name] = result
    if total > RATIO_FLOOR_BYTES and total > MAX_RATIO * max(size, 1):
        errors.append(Finding("suspicious_compression", "The archive has a suspicious compression ratio."))
    return contents, errors


def read_archive(data: bytes) -> ArchiveContents:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, OSError):
        return ArchiveContents(None, (), (Finding("archive_invalid", "The upload is not a valid .zip archive."),), ())
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ENTRIES:
            return ArchiveContents(
                None, (), (Finding("too_many_entries", f"An archive has at most {MAX_ENTRIES} entries."),), ()
            )
        errors = structural_errors(infos)
        if errors:
            return ArchiveContents(None, (), tuple(errors[:MAX_FINDINGS]), ())
        return assemble(archive, infos, len(data))


def assemble(archive: zipfile.ZipFile, infos: Sequence[zipfile.ZipInfo], size: int) -> ArchiveContents:
    warnings: list[Finding] = []
    kept: list[zipfile.ZipInfo] = []
    for info in infos:
        if is_ignored_path(info.filename.rstrip("/")):
            if not info.is_dir():
                warnings.append(
                    Finding("file_ignored", "The file is a system artifact and was left out.", info.filename)
                )
            continue
        if not info.is_dir():
            kept.append(info)
    prefix = common_prefix([info.filename for info in kept])
    if prefix is None:
        error = Finding(
            "skill_md_missing", "SKILL.md must sit at the root of the archive or inside one top-level folder."
        )
        return ArchiveContents(None, (), (error,), tuple(warnings))
    entries = [Entry(info, info.filename.removeprefix(prefix)) for info in kept]
    contents, errors = load_entries(archive, entries, size)
    if errors:
        return ArchiveContents(None, (), tuple(errors), tuple(warnings))
    skill_md = contents.pop(SKILL_FILE_NAME, None)
    files = tuple(SkillFileData(path, data) for path, data in sorted(contents.items()))
    return ArchiveContents(skill_md, files, (), tuple(warnings))


def build_archive(folder: str, skill_md: bytes, files: Sequence[SkillFileData]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, data in [(SKILL_FILE_NAME, skill_md), *((item.path, item.data) for item in files)]:
            info = zipfile.ZipInfo(f"{folder}/{path}", date_time=FIXED_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = FILE_MODE << 16
            archive.writestr(info, data)
    return buffer.getvalue()
