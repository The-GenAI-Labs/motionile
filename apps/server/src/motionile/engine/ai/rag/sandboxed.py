import asyncio
import contextlib
import os
import signal
import struct
import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from motionile.engine.ai.rag.document import (
    ALL_FORMATS,
    MAX_HEADING_LEVEL,
    BlockKind,
    ContentFormat,
    DocumentBlock,
    ExtractedDocument,
    ExtractionLimits,
)
from motionile.engine.ai.rag.errors import (
    ContentTooLarge,
    ExtractionError,
    LimitName,
    LoginWallDetected,
    NoExtractableText,
    UnsupportedContent,
)
from motionile.engine.skill_archive import ArchiveContents, ArchiveFile, ArchiveFinding, ArchiveLimits

WORKER_MODULE: Final = "motionile.engine.parse_worker"
HEADER_LENGTH: Final = struct.Struct("!I")
MAX_HEADER_BYTES: Final = 16 * 1024
READ_CHUNK_BYTES: Final = 64 * 1024
REPLY_BYTES_PER_CHARACTER: Final = 8
REPLY_OVERHEAD_BYTES: Final = 1024 * 1024
MAX_TITLE_CHARACTERS: Final = 1000
MAX_LANGUAGE_CHARACTERS: Final = 32
PARSER_FAILED: Final = "parser_failed"
ARCHIVE_UNREADABLE: Final = ArchiveFinding("archive_invalid", "The archive could not be inspected.")
MAX_ARCHIVE_FINDINGS: Final = 64
MAX_FINDING_CHARACTERS: Final = 1000
ARCHIVE_REPLY_FACTOR: Final = 2
REASON_PATTERN: Final = r"^[a-z][a-z0-9_]{0,59}$"

type FailureCode = Literal["unsupported_content", "content_too_large", "login_wall", "no_extractable_text"]
FAILURE_CODES: Final[dict[str, FailureCode]] = {
    UnsupportedContent.code: "unsupported_content",
    ContentTooLarge.code: "content_too_large",
    LoginWallDetected.code: "login_wall",
    NoExtractableText.code: "no_extractable_text",
}
type WireBlock = tuple[
    BlockKind,
    str,
    Annotated[int, Field(ge=0, le=MAX_HEADING_LEVEL)],
    Annotated[str, Field(min_length=1, max_length=MAX_LANGUAGE_CHARACTERS)] | None,
    Annotated[int, Field(ge=1)] | None,
]


class WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class WireLimits(WireModel):
    max_bytes: Annotated[int, Field(ge=1)]
    max_pages: Annotated[int, Field(ge=1)]
    max_characters: Annotated[int, Field(ge=1)]
    truncate_characters: bool

    @classmethod
    def of(cls, limits: ExtractionLimits) -> Self:
        return cls(
            max_bytes=limits.max_bytes,
            max_pages=limits.max_pages,
            max_characters=limits.max_characters,
            truncate_characters=limits.truncate_characters,
        )

    def extraction_limits(self) -> ExtractionLimits:
        return ExtractionLimits(
            max_bytes=self.max_bytes,
            max_pages=self.max_pages,
            max_characters=self.max_characters,
            truncate_characters=self.truncate_characters,
        )


class ParseRequest(WireModel):
    operation: Literal["extract_document"] = "extract_document"
    limits: WireLimits
    allowed: Annotated[list[ContentFormat], Field(min_length=1, max_length=len(ALL_FORMATS))]
    declared: ContentFormat | None = None


class WireArchiveLimits(WireModel):
    max_archive_bytes: Annotated[int, Field(ge=1)]
    max_entries: Annotated[int, Field(ge=1)]
    max_file_bytes: Annotated[int, Field(ge=1)]
    max_total_bytes: Annotated[int, Field(ge=1)]
    max_path_length: Annotated[int, Field(ge=1)]

    @classmethod
    def of(cls, limits: ArchiveLimits) -> Self:
        return cls(
            max_archive_bytes=limits.max_archive_bytes,
            max_entries=limits.max_entries,
            max_file_bytes=limits.max_file_bytes,
            max_total_bytes=limits.max_total_bytes,
            max_path_length=limits.max_path_length,
        )

    def archive_limits(self) -> ArchiveLimits:
        return ArchiveLimits(
            max_archive_bytes=self.max_archive_bytes,
            max_entries=self.max_entries,
            max_file_bytes=self.max_file_bytes,
            max_total_bytes=self.max_total_bytes,
            max_path_length=self.max_path_length,
        )


class ArchiveRequest(WireModel):
    operation: Literal["inspect_skill_archive"] = "inspect_skill_archive"
    limits: WireArchiveLimits


type WorkerRequest = Annotated[ParseRequest | ArchiveRequest, Field(discriminator="operation")]
WORKER_REQUEST: Final = TypeAdapter[WorkerRequest](WorkerRequest)


class WireDocument(WireModel):
    format: ContentFormat
    title: Annotated[str, Field(max_length=MAX_TITLE_CHARACTERS)] | None
    blocks: list[WireBlock]
    page_count: Annotated[int, Field(ge=0)] | None
    truncated: bool

    @classmethod
    def of(cls, document: ExtractedDocument) -> Self:
        return cls(
            format=document.format,
            title=document.title,
            blocks=[(block.kind, block.text, block.level, block.language, block.page) for block in document.blocks],
            page_count=document.page_count,
            truncated=document.truncated,
        )

    def document(self) -> ExtractedDocument:
        return ExtractedDocument(
            format=self.format,
            title=self.title,
            blocks=tuple(
                DocumentBlock(kind, text, level, language, page) for kind, text, level, language, page in self.blocks
            ),
            page_count=self.page_count,
            truncated=self.truncated,
        )


class WireFailure(WireModel):
    code: FailureCode
    reason: Annotated[str, Field(pattern=REASON_PATTERN)]
    limit: LimitName | None = None

    @classmethod
    def of(cls, error: ExtractionError) -> Self | None:
        code = FAILURE_CODES.get(error.code)
        if code is None:
            return None
        limit = error.limit if isinstance(error, ContentTooLarge) else None
        return cls(code=code, reason=error.reason, limit=limit)

    def error(self) -> ExtractionError:
        if self.code == "content_too_large":
            return ContentTooLarge(self.limit) if self.limit is not None else UnsupportedContent(PARSER_FAILED)
        if self.code == "login_wall":
            return LoginWallDetected(self.reason)
        if self.code == "no_extractable_text":
            return NoExtractableText(self.reason)
        return UnsupportedContent(self.reason)


class ParseReply(WireModel):
    document: WireDocument | None = None
    failure: WireFailure | None = None

    @model_validator(mode="after")
    def exactly_one_outcome(self) -> Self:
        if (self.document is None) == (self.failure is None):
            raise ValueError("a parse reply carries either a document or a failure")
        return self


class WireFinding(WireModel):
    code: Annotated[str, Field(pattern=REASON_PATTERN)]
    message: Annotated[str, Field(min_length=1, max_length=MAX_FINDING_CHARACTERS)]
    path: Annotated[str, Field(max_length=MAX_FINDING_CHARACTERS)] | None = None

    @classmethod
    def of(cls, finding: ArchiveFinding) -> Self:
        return cls(
            code=finding.code,
            message=finding.message[:MAX_FINDING_CHARACTERS],
            path=finding.path[:MAX_FINDING_CHARACTERS] if finding.path is not None else None,
        )

    def finding(self) -> ArchiveFinding:
        return ArchiveFinding(self.code, self.message, self.path)


class WireArchiveFile(WireModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, ser_json_bytes="base64", val_json_bytes="base64"
    )

    path: Annotated[str, Field(min_length=1, max_length=MAX_FINDING_CHARACTERS)]
    data: bytes


class ArchiveReply(WireModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, ser_json_bytes="base64", val_json_bytes="base64"
    )

    skill_md: bytes | None
    files: list[WireArchiveFile]
    errors: Annotated[list[WireFinding], Field(max_length=MAX_ARCHIVE_FINDINGS)]
    warnings: Annotated[list[WireFinding], Field(max_length=MAX_ARCHIVE_FINDINGS)]

    @classmethod
    def of(cls, contents: ArchiveContents) -> Self:
        return cls(
            skill_md=contents.skill_md,
            files=[WireArchiveFile(path=item.path, data=item.data) for item in contents.files],
            errors=[WireFinding.of(item) for item in contents.errors[:MAX_ARCHIVE_FINDINGS]],
            warnings=[WireFinding.of(item) for item in contents.warnings[:MAX_ARCHIVE_FINDINGS]],
        )

    def contents(self) -> ArchiveContents:
        return ArchiveContents(
            skill_md=self.skill_md,
            files=tuple(ArchiveFile(item.path, item.data) for item in self.files),
            errors=tuple(item.finding() for item in self.errors),
            warnings=tuple(item.finding() for item in self.warnings),
        )


@dataclass(frozen=True, slots=True)
class ParseProcessConfig:
    python: str = sys.executable
    memory_mib: int = 1024
    cpu_seconds: int = 20
    wall_seconds: float = 30.0
    open_files: int = 64
    require_limits: bool = True
    environment: Mapping[str, str] = field(default_factory=dict[str, str])

    def __post_init__(self) -> None:
        if min(self.memory_mib, self.cpu_seconds, self.open_files) < 1 or self.wall_seconds <= 0:
            raise ValueError("parser process limits must be positive")

    def arguments(self) -> list[str]:
        command = [
            self.python,
            "-I",
            "-B",
            "-m",
            WORKER_MODULE,
            "--memory-mib",
            str(self.memory_mib),
            "--cpu-seconds",
            str(self.cpu_seconds),
            "--open-files",
            str(self.open_files),
        ]
        if self.require_limits:
            command.append("--require-limits")
        return command


def reply_cap(limits: ExtractionLimits) -> int:
    return limits.max_characters * REPLY_BYTES_PER_CHARACTER + REPLY_OVERHEAD_BYTES


def archive_reply_cap(limits: ArchiveLimits) -> int:
    return limits.max_total_bytes * ARCHIVE_REPLY_FACTOR + REPLY_OVERHEAD_BYTES


def decode_archive_reply(raw: bytes, limits: ArchiveLimits) -> ArchiveContents:
    try:
        contents = ArchiveReply.model_validate_json(raw).contents()
    except ValidationError:
        return ArchiveContents.refused(ARCHIVE_UNREADABLE)
    total = sum(len(item.data) for item in contents.files) + len(contents.skill_md or b"")
    if total > limits.max_total_bytes:
        return ArchiveContents.refused(ARCHIVE_UNREADABLE)
    return contents


def encode_request(request: ParseRequest | ArchiveRequest) -> bytes:
    header = request.model_dump_json().encode("utf-8")
    if len(header) > MAX_HEADER_BYTES:
        raise ValueError("the parse request header is too large")
    return HEADER_LENGTH.pack(len(header)) + header


def decode_reply(raw: bytes, limits: ExtractionLimits) -> ExtractedDocument:
    try:
        reply = ParseReply.model_validate_json(raw)
    except ValidationError:
        raise UnsupportedContent(PARSER_FAILED) from None
    if reply.failure is not None:
        raise reply.failure.error()
    if reply.document is None:
        raise UnsupportedContent(PARSER_FAILED)
    document = reply.document.document()
    if document.character_count > limits.max_characters or not document.blocks:
        raise UnsupportedContent(PARSER_FAILED)
    return document


def kill_process_tree(process: asyncio.subprocess.Process) -> None:
    if sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        process.kill()


async def feed(stream: asyncio.StreamWriter, header: bytes, data: bytes) -> None:
    with contextlib.suppress(BrokenPipeError, ConnectionResetError):
        stream.write(header)
        stream.write(data)
        await stream.drain()
    stream.close()
    with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError):
        await stream.wait_closed()


async def read_capped(stream: asyncio.StreamReader, cap: int) -> bytes | None:
    chunks: list[bytes] = []
    received = 0
    while True:
        chunk = await stream.read(READ_CHUNK_BYTES)
        if not chunk:
            return b"".join(chunks)
        received += len(chunk)
        if received > cap:
            return None
        chunks.append(chunk)


async def run_worker(header: bytes, data: bytes, cap: int, process: ParseProcessConfig) -> tuple[int, bytes | None]:
    child = await asyncio.create_subprocess_exec(
        *process.arguments(),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=dict(process.environment),
        start_new_session=True,
    )
    if child.stdin is None or child.stdout is None:
        kill_process_tree(child)
        await child.wait()
        raise UnsupportedContent(PARSER_FAILED)
    writer = asyncio.create_task(feed(child.stdin, header, data))
    try:
        async with asyncio.timeout(process.wall_seconds):
            output = await read_capped(child.stdout, cap)
            if output is None:
                kill_process_tree(child)
            await writer
            returncode = await child.wait()
    except BaseException:
        kill_process_tree(child)
        writer.cancel()
        with contextlib.suppress(asyncio.CancelledError, BrokenPipeError, ConnectionResetError, OSError):
            await writer
        await child.wait()
        raise
    return returncode, output


async def extract_in_subprocess(
    data: bytes,
    *,
    limits: ExtractionLimits,
    process: ParseProcessConfig,
    allowed: Collection[ContentFormat] = ALL_FORMATS,
    declared: ContentFormat | None = None,
) -> ExtractedDocument:
    if len(data) > limits.max_bytes:
        raise ContentTooLarge("bytes")
    request = ParseRequest(limits=WireLimits.of(limits), allowed=sorted(set(allowed)), declared=declared)
    returncode, output = await run_worker(encode_request(request), data, reply_cap(limits), process)
    if returncode != 0 or output is None:
        raise UnsupportedContent(PARSER_FAILED)
    return decode_reply(output, limits)


async def inspect_archive_in_subprocess(
    data: bytes, *, limits: ArchiveLimits, process: ParseProcessConfig
) -> ArchiveContents:
    if len(data) > limits.max_archive_bytes:
        return ArchiveContents.refused(ArchiveFinding("archive_too_large", "The archive is larger than allowed."))
    request = ArchiveRequest(limits=WireArchiveLimits.of(limits))
    returncode, output = await run_worker(encode_request(request), data, archive_reply_cap(limits), process)
    if returncode != 0 or output is None:
        return ArchiveContents.refused(ARCHIVE_UNREADABLE)
    return decode_archive_reply(output, limits)
