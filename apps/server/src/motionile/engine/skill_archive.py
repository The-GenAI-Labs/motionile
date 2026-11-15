import io
import re
import stat
import unicodedata
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

SKILL_FILE_NAME: Final = "SKILL.md"
CHUNK_BYTES: Final = 64 * 1024
MAX_RATIO: Final = 100
RATIO_FLOOR_BYTES: Final = 256 * 1024
ALLOWED_COMPRESSION: Final = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
ENCRYPTED_FLAG: Final = 0x1
NUL: Final = "\x00"
MAX_FINDINGS: Final = 10
SEGMENT_PATTERN: Final = re.compile(r"^[A-Za-z0-9._-]+$")
IGNORED_NAMES: Final = frozenset({".ds_store", "thumbs.db", "desktop.ini"})
IGNORED_DIRECTORIES: Final = frozenset({"__macosx"})


@dataclass(frozen=True, slots=True)
class ArchiveLimits:
    max_archive_bytes: int
    max_entries: int
    max_file_bytes: int
    max_total_bytes: int
    max_path_length: int

    def __post_init__(self) -> None:
        values = (
            self.max_archive_bytes,
            self.max_entries,
            self.max_file_bytes,
            self.max_total_bytes,
            self.max_path_length,
        )
        if min(values) < 1:
            raise ValueError("archive limits must be positive")


@dataclass(frozen=True, slots=True)
class ArchiveFinding:
    code: str
    message: str
    path: str | None = None


@dataclass(frozen=True, slots=True)
class ArchiveFile:
    path: str
    data: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class ArchiveContents:
    skill_md: bytes | None
    files: tuple[ArchiveFile, ...]
    errors: tuple[ArchiveFinding, ...]
    warnings: tuple[ArchiveFinding, ...]

    @classmethod
    def refused(cls, error: ArchiveFinding, warnings: Sequence[ArchiveFinding] = ()) -> "ArchiveContents":
        return cls(None, (), (error,), tuple(warnings))


@dataclass(frozen=True, slots=True)
class Entry:
    info: zipfile.ZipInfo
    name: str


def path_problem(path: str, max_length: int) -> ArchiveFinding | None:
    if not path or path != path.strip():
        return ArchiveFinding("path_invalid", "A file path is empty or has surrounding whitespace.", path)
    if "\\" in path or path.startswith("/") or (len(path) > 1 and path[1] == ":"):
        return ArchiveFinding("path_absolute", "File paths must be relative and use forward slashes.", path)
    if len(path) > max_length:
        return ArchiveFinding("path_too_long", f"A file path is longer than {max_length} characters.", path)
    segments = path.split("/")
    if any(segment in {"", ".", ".."} for segment in segments) or ".." in path:
        return ArchiveFinding("path_traversal", "File paths must not contain empty, . or .. segments.", path)
    if any(SEGMENT_PATTERN.fullmatch(segment) is None for segment in segments):
        return ArchiveFinding(
            "path_invalid", "File paths may contain only letters, digits, dots, hyphens and underscores.", path
        )
    return None


def is_ignored_path(path: str) -> bool:
    segments = [segment.lower() for segment in path.split("/")]
    return segments[-1] in IGNORED_NAMES or segments[0] in IGNORED_DIRECTORIES or segments[-1].startswith("._")


def entry_problem(info: zipfile.ZipInfo, limits: ArchiveLimits) -> ArchiveFinding | None:
    name = info.filename
    mode = info.external_attr >> 16
    if NUL in info.orig_filename or NUL in name:
        return ArchiveFinding("path_invalid", "An archive entry has an invalid name.")
    if stat.S_IFMT(mode) not in {0, stat.S_IFREG, stat.S_IFDIR}:
        return ArchiveFinding("symlink_not_allowed", "Links and special files are not allowed in an archive.", name)
    if info.flag_bits & ENCRYPTED_FLAG:
        return ArchiveFinding("archive_encrypted", "Encrypted archives are not supported.", name)
    if info.compress_type not in ALLOWED_COMPRESSION:
        return ArchiveFinding("archive_invalid", "The archive uses an unsupported compression method.", name)
    stripped = name.rstrip("/")
    if not stripped:
        return ArchiveFinding("path_invalid", "An entry has no name.")
    return path_problem(stripped, limits.max_path_length)


def folded(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def structural_errors(entries: Sequence[zipfile.ZipInfo], limits: ArchiveLimits) -> list[ArchiveFinding]:
    errors: list[ArchiveFinding] = []
    seen: dict[str, str] = {}
    for info in entries:
        problem = entry_problem(info, limits)
        if problem is not None:
            errors.append(problem)
            continue
        key = folded(info.filename.rstrip("/"))
        if key in seen:
            errors.append(
                ArchiveFinding("duplicate_path", f"The entry repeats {seen[key]} after normalization.", info.filename)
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


def read_limited(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes | ArchiveFinding:
    collected = bytearray()
    try:
        with archive.open(info) as stream:
            while chunk := stream.read(CHUNK_BYTES):
                collected.extend(chunk)
                if len(collected) > limit:
                    return ArchiveFinding(
                        "archive_too_large", "The archive expands to more than the allowed size.", info.filename
                    )
    except (zipfile.BadZipFile, RuntimeError, EOFError, OSError, NotImplementedError):
        return ArchiveFinding("archive_invalid", "An archive entry could not be read.", info.filename)
    if len(collected) > RATIO_FLOOR_BYTES and len(collected) > MAX_RATIO * max(info.compress_size, 1):
        return ArchiveFinding(
            "suspicious_compression", "An archive entry has a suspicious compression ratio.", info.filename
        )
    return bytes(collected)


def load_entries(
    archive: zipfile.ZipFile, entries: Sequence[Entry], size: int, limits: ArchiveLimits
) -> tuple[dict[str, bytes], list[ArchiveFinding]]:
    contents: dict[str, bytes] = {}
    errors: list[ArchiveFinding] = []
    total = 0
    for entry in entries:
        result = read_limited(archive, entry.info, min(limits.max_file_bytes, limits.max_total_bytes - total))
        if isinstance(result, ArchiveFinding):
            errors.append(result)
            break
        total += len(result)
        contents[entry.name] = result
    if total > RATIO_FLOOR_BYTES and total > MAX_RATIO * max(size, 1):
        errors.append(ArchiveFinding("suspicious_compression", "The archive has a suspicious compression ratio."))
    return contents, errors


def assemble(
    archive: zipfile.ZipFile, infos: Sequence[zipfile.ZipInfo], size: int, limits: ArchiveLimits
) -> ArchiveContents:
    warnings: list[ArchiveFinding] = []
    kept: list[zipfile.ZipInfo] = []
    for info in infos:
        if is_ignored_path(info.filename.rstrip("/")):
            if not info.is_dir():
                warnings.append(
                    ArchiveFinding("file_ignored", "The file is a system artifact and was left out.", info.filename)
                )
            continue
        if not info.is_dir():
            kept.append(info)
    prefix = common_prefix([info.filename for info in kept])
    if prefix is None:
        error = ArchiveFinding(
            "skill_md_missing", "SKILL.md must sit at the root of the archive or inside one top-level folder."
        )
        return ArchiveContents.refused(error, warnings)
    entries = [Entry(info, info.filename.removeprefix(prefix)) for info in kept]
    contents, errors = load_entries(archive, entries, size, limits)
    if errors:
        return ArchiveContents(None, (), tuple(errors), tuple(warnings))
    skill_md = contents.pop(SKILL_FILE_NAME, None)
    files = tuple(ArchiveFile(path, data) for path, data in sorted(contents.items()))
    return ArchiveContents(skill_md, files, (), tuple(warnings))


def read_archive(data: bytes, limits: ArchiveLimits) -> ArchiveContents:
    if len(data) > limits.max_archive_bytes:
        return ArchiveContents.refused(ArchiveFinding("archive_too_large", "The archive is larger than allowed."))
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, OSError):
        return ArchiveContents.refused(ArchiveFinding("archive_invalid", "The upload is not a valid .zip archive."))
    with archive:
        infos = archive.infolist()
        if len(infos) > limits.max_entries:
            return ArchiveContents.refused(
                ArchiveFinding("too_many_entries", f"An archive has at most {limits.max_entries} entries.")
            )
        errors = structural_errors(infos, limits)
        if errors:
            return ArchiveContents(None, (), tuple(errors[:MAX_FINDINGS]), ())
        return assemble(archive, infos, len(data), limits)
