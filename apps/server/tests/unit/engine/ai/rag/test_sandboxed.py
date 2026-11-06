import asyncio
import struct
from dataclasses import replace

import orjson
import pytest
from tests.unit.engine.ai.rag.documents import limits

from motionile.engine.ai.rag import (
    ContentTooLarge,
    DocumentBlock,
    ExtractedDocument,
    ExtractionError,
    LoginWallDetected,
    NoExtractableText,
    UnsupportedContent,
    sandboxed,
)
from motionile.engine.ai.rag.sandboxed import (
    ParseProcessConfig,
    ParseReply,
    ParseRequest,
    WireDocument,
    WireFailure,
    WireLimits,
    decode_reply,
    encode_request,
    extract_in_subprocess,
    read_capped,
    reply_cap,
)

DOCUMENT = ExtractedDocument(
    format="pdf",
    title="Report",
    blocks=(
        DocumentBlock("heading", "Findings", level=2, page=1),
        DocumentBlock("code", "print(1)", language="python", page=2),
        DocumentBlock("paragraph", "Plain text.", page=2),
    ),
    page_count=2,
    truncated=True,
)
LIMITS = limits(max_characters=1000)


def reply_bytes(reply: ParseReply) -> bytes:
    return reply.model_dump_json().encode()


def test_documents_round_trip_through_the_wire_format() -> None:
    raw = reply_bytes(ParseReply(document=WireDocument.of(DOCUMENT)))

    assert decode_reply(raw, LIMITS) == DOCUMENT


@pytest.mark.parametrize(
    "error",
    [
        UnsupportedContent("format_not_allowed"),
        ContentTooLarge("expanded_bytes"),
        NoExtractableText("pdf_without_text"),
        LoginWallDetected("paywall"),
    ],
)
def test_failures_round_trip_to_the_same_extraction_error(error: ExtractionError) -> None:
    failure = WireFailure.of(error)
    assert failure is not None

    with pytest.raises(type(error)) as raised:
        decode_reply(reply_bytes(ParseReply(failure=failure)), LIMITS)

    assert raised.value.code == error.code
    assert raised.value.reason == error.reason


def test_unknown_extraction_errors_have_no_wire_failure() -> None:
    assert WireFailure.of(ExtractionError("anything")) is None


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"not json",
        b"{}",
        orjson.dumps({"document": None, "failure": None}),
        orjson.dumps({"failure": {"code": "unsupported_content", "reason": "Not A Slug"}}),
        orjson.dumps({"failure": {"code": "made_up", "reason": "corrupt"}}),
        orjson.dumps({"failure": {"code": "content_too_large", "reason": "pages", "limit": "galaxies"}}),
        orjson.dumps(
            {
                "document": {
                    "format": "pdf",
                    "title": None,
                    "blocks": [["heading", "x", 9, None, None]],
                    "page_count": 1,
                    "truncated": False,
                }
            }
        ),
        orjson.dumps(
            {
                "document": {
                    "format": "exe",
                    "title": None,
                    "blocks": [["paragraph", "x", 0, None, None]],
                    "page_count": None,
                    "truncated": False,
                },
            }
        ),
        orjson.dumps(
            {
                "document": {
                    "format": "text",
                    "title": None,
                    "blocks": [["paragraph", "x", 0, None, None]],
                    "page_count": None,
                    "truncated": False,
                    "extra": True,
                }
            }
        ),
    ],
)
def test_malformed_replies_are_parser_failures(raw: bytes) -> None:
    with pytest.raises(UnsupportedContent) as raised:
        decode_reply(raw, LIMITS)

    assert raised.value.reason == "parser_failed"


def test_a_reply_above_the_character_limit_is_a_parser_failure() -> None:
    document = ExtractedDocument("text", None, (DocumentBlock("paragraph", "x" * 1001),))

    with pytest.raises(UnsupportedContent, match="parser_failed"):
        decode_reply(reply_bytes(ParseReply(document=WireDocument.of(document))), LIMITS)


def test_an_empty_document_reply_is_a_parser_failure() -> None:
    document = ExtractedDocument("text", None, ())

    with pytest.raises(UnsupportedContent, match="parser_failed"):
        decode_reply(reply_bytes(ParseReply(document=WireDocument.of(document))), LIMITS)


def test_a_size_failure_without_a_limit_is_a_parser_failure() -> None:
    raw = orjson.dumps({"failure": {"code": "content_too_large", "reason": "bytes"}})

    with pytest.raises(UnsupportedContent, match="parser_failed"):
        decode_reply(raw, LIMITS)


def test_requests_are_length_prefixed_json() -> None:
    request = ParseRequest(limits=WireLimits.of(LIMITS), allowed=["pdf", "text"], declared="pdf")

    encoded = encode_request(request)

    (length,) = struct.unpack("!I", encoded[:4])
    assert length == len(encoded) - 4
    assert ParseRequest.model_validate_json(encoded[4:]) == request
    assert request.limits.extraction_limits() == LIMITS


def test_the_process_config_builds_an_isolated_command() -> None:
    config = ParseProcessConfig(python="/usr/bin/python3", memory_mib=512, cpu_seconds=10, wall_seconds=15)

    assert config.arguments() == [
        "/usr/bin/python3",
        "-I",
        "-B",
        "-m",
        "motionile.engine.parse_worker",
        "--memory-mib",
        "512",
        "--cpu-seconds",
        "10",
        "--open-files",
        "64",
        "--require-limits",
    ]
    assert "--require-limits" not in ParseProcessConfig(require_limits=False).arguments()


@pytest.mark.parametrize(
    "options",
    [{"memory_mib": 0}, {"open_files": 0}, {"cpu_seconds": 0}, {"wall_seconds": 0.0}],
)
def test_invalid_process_limits_are_refused(options: dict[str, int | float]) -> None:
    with pytest.raises(ValueError, match="parser"):
        replace(ParseProcessConfig(), **options)


def test_the_reply_cap_scales_with_the_character_limit() -> None:
    assert reply_cap(limits(max_characters=10)) == 80 + 1024 * 1024


async def test_capped_reads_stop_once_the_cap_is_exceeded() -> None:
    reader = asyncio.StreamReader()
    reader.feed_data(b"x" * 100)
    reader.feed_eof()
    within = asyncio.StreamReader()
    within.feed_data(b"x" * 100)
    within.feed_eof()

    assert await read_capped(reader, 99) is None
    assert await read_capped(within, 100) == b"x" * 100


async def test_oversized_input_is_refused_before_spawning(monkeypatch: pytest.MonkeyPatch) -> None:
    async def never(*_arguments: object) -> tuple[int, bytes | None]:
        raise AssertionError

    monkeypatch.setattr(sandboxed, "run_worker", never)

    with pytest.raises(ContentTooLarge):
        await extract_in_subprocess(b"x" * 11, limits=limits(max_bytes=10), process=ParseProcessConfig())


@pytest.mark.parametrize("outcome", [(1, b""), (-9, None), (0, None), (70, b"{}")])
async def test_crashed_or_capped_workers_are_parser_failures(
    monkeypatch: pytest.MonkeyPatch, outcome: tuple[int, bytes | None]
) -> None:
    async def worker(*_arguments: object) -> tuple[int, bytes | None]:
        return outcome

    monkeypatch.setattr(sandboxed, "run_worker", worker)

    with pytest.raises(UnsupportedContent, match="parser_failed"):
        await extract_in_subprocess(b"text", limits=LIMITS, process=ParseProcessConfig())


async def test_a_successful_worker_reply_becomes_the_document(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[bytes] = []

    async def worker(header: bytes, data: bytes, cap: int, process: ParseProcessConfig) -> tuple[int, bytes | None]:
        seen.append(header)
        assert (data, cap, process.require_limits) == (b"text", reply_cap(LIMITS), True)
        return 0, reply_bytes(ParseReply(document=WireDocument.of(DOCUMENT)))

    monkeypatch.setattr(sandboxed, "run_worker", worker)

    document = await extract_in_subprocess(
        b"text", limits=LIMITS, process=ParseProcessConfig(), allowed={"text", "pdf"}, declared="text"
    )

    assert document == DOCUMENT
    request = ParseRequest.model_validate_json(seen[0][4:])
    assert (request.allowed, request.declared) == (["pdf", "text"], "text")
