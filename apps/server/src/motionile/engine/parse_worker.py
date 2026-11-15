import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import BinaryIO, Final

if sys.platform != "win32":
    import resource

from pydantic import ValidationError
from pypdf import apply_configuration

from motionile.engine.ai.rag.errors import ExtractionError
from motionile.engine.ai.rag.extract import extract_document
from motionile.engine.ai.rag.sandboxed import (
    HEADER_LENGTH,
    MAX_HEADER_BYTES,
    WORKER_REQUEST,
    ArchiveReply,
    ArchiveRequest,
    ParseReply,
    ParseRequest,
    WireDocument,
    WireFailure,
)
from motionile.engine.skill_archive import read_archive

EXIT_OK: Final = 0
EXIT_BAD_REQUEST: Final = 2
EXIT_LIMITS_UNAVAILABLE: Final = 3
EXIT_PARSER_CRASHED: Final = 70
EXIT_OUT_OF_MEMORY: Final = 71
MEBIBYTE: Final = 1024 * 1024
MAX_MEMORY_MIB: Final = 16 * 1024
MAX_CPU_SECONDS: Final = 600
MAX_OPEN_FILES: Final = 4096
PDF_STREAM_LIMIT: Final = 32_000_000
PDF_DECODING_WORK_LIMIT: Final = 128_000_000
PDF_XFORM_INVOCATIONS: Final = 2_000
FLAGS: Final = {"--memory-mib": "memory_mib", "--cpu-seconds": "cpu_seconds", "--open-files": "open_files"}
UPPER_BOUNDS: Final = {"memory_mib": MAX_MEMORY_MIB, "cpu_seconds": MAX_CPU_SECONDS, "open_files": MAX_OPEN_FILES}


@dataclass(frozen=True, slots=True)
class WorkerArguments:
    memory_mib: int
    cpu_seconds: int
    open_files: int
    require_limits: bool


type Limiter = Callable[[WorkerArguments], bool]


def parse_arguments(argv: Sequence[str]) -> WorkerArguments:
    values: dict[str, int] = {}
    require_limits = False
    remaining = list(argv)
    while remaining:
        flag = remaining.pop(0)
        if flag == "--require-limits":
            require_limits = True
            continue
        name = FLAGS.get(flag)
        if name is None or not remaining or name in values:
            raise ValueError("unexpected worker argument")
        value = int(remaining.pop(0))
        if not 1 <= value <= UPPER_BOUNDS[name]:
            raise ValueError("worker limit out of range")
        values[name] = value
    if set(values) != set(FLAGS.values()):
        raise ValueError("missing worker limit")
    return WorkerArguments(
        memory_mib=values["memory_mib"],
        cpu_seconds=values["cpu_seconds"],
        open_files=values["open_files"],
        require_limits=require_limits,
    )


def apply_process_limits(arguments: WorkerArguments) -> bool:
    if sys.platform == "win32":
        return False

    def lower(limit: int, soft: int, hard: int) -> None:
        _, current_hard = resource.getrlimit(limit)
        if current_hard != resource.RLIM_INFINITY:
            hard = min(hard, current_hard)
            soft = min(soft, hard)
        resource.setrlimit(limit, (soft, hard))

    try:
        lower(resource.RLIMIT_CORE, 0, 0)
        lower(resource.RLIMIT_FSIZE, 0, 0)
        lower(resource.RLIMIT_NOFILE, arguments.open_files, arguments.open_files)
        lower(resource.RLIMIT_CPU, arguments.cpu_seconds, arguments.cpu_seconds + 1)
        lower(resource.RLIMIT_AS, arguments.memory_mib * MEBIBYTE, arguments.memory_mib * MEBIBYTE)
        lower(resource.RLIMIT_NPROC, 0, 0)
    except (ValueError, OSError):
        return False
    return True


def read_exactly(stream: BinaryIO, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("truncated parse request")
    return data


def input_limit(request: ParseRequest | ArchiveRequest) -> int:
    if isinstance(request, ArchiveRequest):
        return request.limits.max_archive_bytes
    return request.limits.max_bytes


def read_request(stream: BinaryIO) -> tuple[ParseRequest | ArchiveRequest, bytes]:
    (header_length,) = HEADER_LENGTH.unpack(read_exactly(stream, HEADER_LENGTH.size))
    if not 1 <= header_length <= MAX_HEADER_BYTES:
        raise ValueError("invalid parse request header")
    request = WORKER_REQUEST.validate_json(read_exactly(stream, header_length))
    data = stream.read(input_limit(request) + 1)
    return request, data


def inspect_archive(request: ArchiveRequest, data: bytes) -> ArchiveReply:
    return ArchiveReply.of(read_archive(data, request.limits.archive_limits()))


def handle(request: ParseRequest | ArchiveRequest, data: bytes) -> ParseReply | ArchiveReply:
    if isinstance(request, ArchiveRequest):
        return inspect_archive(request, data)
    return extract(request, data)


def extract(request: ParseRequest, data: bytes) -> ParseReply:
    limits = request.limits.extraction_limits()
    with apply_configuration(
        jbig2dec_binary=None,
        disable_legacy_handling=True,
        maximum_declared_stream_length=PDF_STREAM_LIMIT,
        array_based_stream_maximum_output_length=PDF_STREAM_LIMIT,
        lzw_maximum_output_length=PDF_STREAM_LIMIT,
        run_length_maximum_output_length=PDF_STREAM_LIMIT,
        zlib_maximum_output_length=PDF_STREAM_LIMIT,
        brotli_maximum_output_length=PDF_STREAM_LIMIT,
        image_maximum_buffer_size=PDF_STREAM_LIMIT,
        stream_decoding_work_maximum_length=PDF_DECODING_WORK_LIMIT,
        xform_maximum_invocations_per_extraction=PDF_XFORM_INVOCATIONS,
    ):
        try:
            document = extract_document(data, limits=limits, allowed=request.allowed, declared=request.declared)
        except ExtractionError as error:
            failure = WireFailure.of(error)
            if failure is None:
                raise
            return ParseReply(failure=failure)
    return ParseReply(document=WireDocument.of(document))


def serve(
    arguments: WorkerArguments, stdin: BinaryIO, stdout: BinaryIO, *, limiter: Limiter = apply_process_limits
) -> int:
    if not limiter(arguments) and arguments.require_limits:
        return EXIT_LIMITS_UNAVAILABLE
    try:
        request, data = read_request(stdin)
    except (ValueError, ValidationError):
        return EXIT_BAD_REQUEST
    try:
        reply = handle(request, data)
    except MemoryError:
        return EXIT_OUT_OF_MEMORY
    except Exception:
        return EXIT_PARSER_CRASHED
    stdout.write(reply.model_dump_json().encode("utf-8"))
    stdout.flush()
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    try:
        arguments = parse_arguments(sys.argv[1:] if argv is None else argv)
    except ValueError:
        return EXIT_BAD_REQUEST
    return serve(arguments, sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    raise SystemExit(main())
