import asyncio
import struct
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from motionile.engine.safety import MalwareResult
from motionile.engine.safety.malware import ClamdClient, parse_scan_reply, parse_version_reply
from motionile.engine.safety.malware.clamd import StreamPair, UnconfiguredMalwareScanner


@dataclass
class ScriptedReader:
    reply: bytes
    error: BaseException | None = None

    async def readuntil(self, separator: bytes = b"\n") -> bytes:
        if self.error is not None:
            raise self.error
        end = self.reply.find(separator)
        if end < 0:
            raise asyncio.IncompleteReadError(self.reply, None)
        return self.reply[: end + len(separator)]


@dataclass
class RecordingWriter:
    fail_after_writes: int | None = None
    written: list[bytes] = field(default_factory=list[bytes])
    closed: bool = False

    def write(self, data: bytes | bytearray | memoryview) -> None:
        if self.fail_after_writes is not None and len(self.written) >= self.fail_after_writes:
            raise BrokenPipeError
        self.written.append(bytes(data))

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None

    @property
    def payload(self) -> bytes:
        return b"".join(self.written)


@dataclass
class FakeDaemon:
    reader: ScriptedReader
    writer: RecordingWriter = field(default_factory=RecordingWriter)
    connections: list[tuple[str, int]] = field(default_factory=list[tuple[str, int]])
    refuse: bool = False
    delay: float = 0.0

    async def __call__(self, host: str, port: int) -> StreamPair:
        self.connections.append((host, port))
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.refuse:
            raise ConnectionRefusedError
        return self.reader, self.writer


def client_for(daemon: FakeDaemon, *, chunk_bytes: int = 65536, max_stream_bytes: int | None = None) -> ClamdClient:
    return ClamdClient(
        "clamav", 3310, 5.0, connector=daemon, chunk_bytes=chunk_bytes, max_stream_bytes=max_stream_bytes
    )


def instream_chunks(payload: bytes) -> list[bytes]:
    assert payload.startswith(b"zINSTREAM\0")
    body = payload[len(b"zINSTREAM\0") :]
    chunks: list[bytes] = []
    while True:
        (length,) = struct.unpack("!I", body[:4])
        body = body[4:]
        if length == 0:
            assert body == b""
            return chunks
        chunks.append(body[:length])
        body = body[length:]


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("stream: OK", MalwareResult("clean")),
        ("stream: Win.Test.EICAR_HDB-1 FOUND", MalwareResult("infected", "Win.Test.EICAR_HDB-1")),
        ("stream: Eicar-Signature FOUND", MalwareResult("infected", "Eicar-Signature")),
        ("stream: Heuristics.Limits.Exceeded.MaxFileSize FOUND", MalwareResult("too_large")),
        ("INSTREAM size limit exceeded. ERROR", MalwareResult("too_large")),
        ("stream: lstat() failed: No such file. ERROR", MalwareResult("unavailable")),
        ("UNKNOWN COMMAND", MalwareResult("unavailable")),
        ("stream:  FOUND", MalwareResult("unavailable")),
        ("stream: \x07bell FOUND", MalwareResult("unavailable")),
        ("", MalwareResult("unavailable")),
    ],
)
def test_scan_replies_map_to_results(reply: str, expected: MalwareResult) -> None:
    assert parse_scan_reply(reply) == expected


def test_long_signatures_are_truncated_to_the_contract_limit() -> None:
    result = parse_scan_reply("stream: " + "A" * 500 + " FOUND")

    assert result.status == "infected"
    assert result.signature == "A" * 200


def test_version_reply_yields_program_database_and_age() -> None:
    version = parse_version_reply("ClamAV 1.5.4/27812/Mon Nov  3 08:23:11 2026")

    assert version is not None
    assert version.program == "1.5.4"
    assert version.database_version == 27812
    assert version.database_built_at == datetime(2026, 11, 3, 8, 23, 11, tzinfo=UTC)
    assert version.signature_age_hours(datetime(2026, 11, 4, 8, 23, 11, tzinfo=UTC)) == pytest.approx(24.0)


def test_version_reply_without_database_has_no_age() -> None:
    version = parse_version_reply("ClamAV 1.5.4")

    assert version is not None
    assert version.database_version is None
    assert version.signature_age_hours(datetime(2026, 11, 4, tzinfo=UTC)) is None


@pytest.mark.parametrize("reply", ["clamd 1.5", "ClamAV", "ClamAV 1.5.4/x/y"])
def test_unparseable_version_replies_are_none(reply: str) -> None:
    assert parse_version_reply(reply) is None


async def test_instream_frames_the_upload_in_bounded_chunks() -> None:
    daemon = FakeDaemon(ScriptedReader(b"stream: OK\0"))
    data = bytes(range(256)) * 10

    result = await client_for(daemon, chunk_bytes=1000).scan(data)

    assert result == MalwareResult("clean")
    chunks = instream_chunks(daemon.writer.payload)
    assert [len(chunk) for chunk in chunks] == [1000, 1000, 560]
    assert b"".join(chunks) == data
    assert daemon.connections == [("clamav", 3310)]
    assert daemon.writer.closed


async def test_detection_is_reported_with_its_signature() -> None:
    daemon = FakeDaemon(ScriptedReader(b"stream: Win.Test.EICAR_HDB-1 FOUND\0"))

    assert await client_for(daemon).scan(b"payload") == MalwareResult("infected", "Win.Test.EICAR_HDB-1")


async def test_uploads_above_the_stream_limit_are_refused_without_connecting() -> None:
    daemon = FakeDaemon(ScriptedReader(b"stream: OK\0"))

    result = await client_for(daemon, max_stream_bytes=10).scan(b"x" * 11)

    assert result == MalwareResult("too_large")
    assert daemon.connections == []


async def test_a_daemon_that_closes_mid_stream_still_reports_the_size_limit() -> None:
    daemon = FakeDaemon(ScriptedReader(b"INSTREAM size limit exceeded. ERROR\0"), RecordingWriter(fail_after_writes=2))

    assert await client_for(daemon, chunk_bytes=4).scan(b"x" * 64) == MalwareResult("too_large")


async def test_refused_connections_are_unavailable() -> None:
    daemon = FakeDaemon(ScriptedReader(b""), refuse=True)

    assert await client_for(daemon).scan(b"data") == MalwareResult("unavailable")
    assert not await client_for(daemon).ping()
    assert await client_for(daemon).version() is None


async def test_a_reply_without_terminator_is_unavailable() -> None:
    daemon = FakeDaemon(ScriptedReader(b""))

    assert await client_for(daemon).scan(b"data") == MalwareResult("unavailable")


async def test_an_overlong_reply_is_unavailable() -> None:
    daemon = FakeDaemon(ScriptedReader(b"", error=asyncio.LimitOverrunError("too long", 5000)))

    assert await client_for(daemon).scan(b"data") == MalwareResult("unavailable")


async def test_a_slow_daemon_times_out_as_unavailable() -> None:
    daemon = FakeDaemon(ScriptedReader(b"stream: OK\0"), delay=1.0)
    client = ClamdClient("clamav", 3310, 0.01, connector=daemon)

    assert await client.scan(b"data") == MalwareResult("unavailable")


async def test_ping_and_version_use_null_terminated_commands() -> None:
    ping_daemon = FakeDaemon(ScriptedReader(b"PONG\0"))
    version_daemon = FakeDaemon(ScriptedReader(b"ClamAV 1.5.4/27812/Mon Nov  3 08:23:11 2026\0"))

    assert await client_for(ping_daemon).ping()
    version = await client_for(version_daemon).version()

    assert ping_daemon.writer.payload == b"zPING\0"
    assert version_daemon.writer.payload == b"zVERSION\0"
    assert version is not None
    assert version.database_version == 27812


@pytest.mark.parametrize("chunk_bytes", [0, 2 * 1024 * 1024])
def test_invalid_chunk_sizes_are_refused(chunk_bytes: int) -> None:
    with pytest.raises(ValueError, match="chunk_bytes"):
        ClamdClient("clamav", chunk_bytes=chunk_bytes)


async def test_an_unconfigured_scanner_is_always_unavailable() -> None:
    assert await UnconfiguredMalwareScanner().scan(b"anything") == MalwareResult("unavailable")
