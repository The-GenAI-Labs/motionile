import io
import struct

import orjson
import pytest
from pypdf import get_configuration
from tests.unit.engine.ai.rag.documents import build_pdf, limits

from motionile.engine import parse_worker
from motionile.engine.ai.rag import ExtractedDocument, ExtractionLimits
from motionile.engine.ai.rag.sandboxed import ParseReply, ParseRequest, WireLimits, encode_request
from motionile.engine.parse_worker import (
    EXIT_BAD_REQUEST,
    EXIT_LIMITS_UNAVAILABLE,
    EXIT_OK,
    EXIT_OUT_OF_MEMORY,
    EXIT_PARSER_CRASHED,
    WorkerArguments,
    parse_arguments,
    serve,
)

ARGUMENTS = WorkerArguments(memory_mib=1024, cpu_seconds=20, open_files=64, require_limits=True)
LIMITS = limits(max_characters=10_000)


def granted(_arguments: WorkerArguments) -> bool:
    return True


def refused(_arguments: WorkerArguments) -> bool:
    return False


def request_bytes(data: bytes, *, allowed: list[str] | None = None) -> bytes:
    request = ParseRequest.model_validate(
        {"limits": WireLimits.of(LIMITS).model_dump(), "allowed": allowed or ["pdf", "docx", "markdown", "text"]}
    )
    return encode_request(request) + data


def run(
    stdin: bytes, *, arguments: WorkerArguments = ARGUMENTS, limiter: parse_worker.Limiter = granted
) -> tuple[int, bytes]:
    output = io.BytesIO()
    code = serve(arguments, io.BytesIO(stdin), output, limiter=limiter)
    return code, output.getvalue()


def test_arguments_are_parsed_strictly() -> None:
    parsed = parse_arguments(["--memory-mib", "512", "--cpu-seconds", "10", "--open-files", "32", "--require-limits"])

    assert parsed == WorkerArguments(memory_mib=512, cpu_seconds=10, open_files=32, require_limits=True)


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["--memory-mib", "512", "--cpu-seconds", "10"],
        ["--memory-mib", "512", "--memory-mib", "512", "--cpu-seconds", "10", "--open-files", "32"],
        ["--memory-mib", "0", "--cpu-seconds", "10", "--open-files", "32"],
        ["--memory-mib", "512", "--cpu-seconds", "10", "--open-files", "32", "--shell"],
        ["--memory-mib", "lots", "--cpu-seconds", "10", "--open-files", "32"],
        ["--memory-mib"],
    ],
)
def test_invalid_arguments_are_refused(argv: list[str]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        parse_arguments(argv)


def test_invalid_arguments_exit_with_bad_request() -> None:
    assert parse_worker.main(["--nope"]) == EXIT_BAD_REQUEST


def test_a_document_is_extracted_and_written_as_a_reply() -> None:
    code, output = run(request_bytes(b"# Title\n\nA paragraph."))

    assert code == EXIT_OK
    reply = ParseReply.model_validate_json(output)
    assert reply.document is not None
    document = reply.document.document()
    assert isinstance(document, ExtractedDocument)
    assert document.title == "Title"
    assert [block.text for block in document.blocks] == ["Title", "A paragraph."]


def test_a_pdf_is_extracted_in_the_worker() -> None:
    code, output = run(request_bytes(build_pdf([["First page line"], ["Second page line"]])))

    reply = ParseReply.model_validate_json(output)
    assert code == EXIT_OK
    assert reply.document is not None
    assert reply.document.page_count == 2


def test_extraction_errors_are_replies_not_crashes() -> None:
    code, output = run(request_bytes(b"plain words", allowed=["pdf"]))

    assert code == EXIT_OK
    assert orjson.loads(output) == {
        "document": None,
        "failure": {"code": "unsupported_content", "reason": "format_not_allowed", "limit": None},
    }


def test_oversized_input_is_reported_as_too_large() -> None:
    small = ExtractionLimits(max_bytes=4, max_pages=1, max_characters=100)
    request = ParseRequest(limits=WireLimits.of(small), allowed=["text"])

    code, output = run(encode_request(request) + b"too many bytes")

    assert code == EXIT_OK
    assert orjson.loads(output)["failure"] == {"code": "content_too_large", "reason": "bytes", "limit": "bytes"}


@pytest.mark.parametrize(
    "stdin",
    [
        b"",
        b"\x00\x00",
        struct.pack("!I", 0),
        struct.pack("!I", 20_000) + b"{}",
        struct.pack("!I", 50) + b"{}",
        struct.pack("!I", 2) + b"{}",
        struct.pack("!I", 4) + b"[1]",
    ],
)
def test_malformed_requests_exit_with_bad_request(stdin: bytes) -> None:
    assert run(stdin) == (EXIT_BAD_REQUEST, b"")


def test_required_limits_that_cannot_be_applied_stop_the_worker() -> None:
    assert run(request_bytes(b"text"), limiter=refused) == (EXIT_LIMITS_UNAVAILABLE, b"")


def test_optional_limits_may_be_unavailable() -> None:
    relaxed = WorkerArguments(memory_mib=1024, cpu_seconds=20, open_files=64, require_limits=False)

    code, _ = run(request_bytes(b"text"), arguments=relaxed, limiter=refused)

    assert code == EXIT_OK


@pytest.mark.parametrize(
    ("error", "expected"), [(MemoryError(), EXIT_OUT_OF_MEMORY), (RuntimeError(), EXIT_PARSER_CRASHED)]
)
def test_unexpected_failures_exit_without_output(
    monkeypatch: pytest.MonkeyPatch, error: BaseException, expected: int
) -> None:
    def explode(*_arguments: object, **_options: object) -> ExtractedDocument:
        raise error

    monkeypatch.setattr(parse_worker, "extract_document", explode)

    assert run(request_bytes(b"text")) == (expected, b"")


def test_pdf_limits_are_tightened_while_extracting(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str | None, int, int]] = []
    original = parse_worker.extract_document

    def observe(data: bytes, **_options: object) -> ExtractedDocument:
        configuration = get_configuration()
        seen.append(
            (
                configuration.jbig2dec_binary,
                configuration.zlib_maximum_output_length,
                configuration.stream_decoding_work_maximum_length,
            )
        )
        return original(data, limits=LIMITS)

    monkeypatch.setattr(parse_worker, "extract_document", observe)

    assert run(request_bytes(b"text"))[0] == EXIT_OK
    assert seen == [(None, 32_000_000, 128_000_000)]
    assert get_configuration().zlib_maximum_output_length == 75_000_000
