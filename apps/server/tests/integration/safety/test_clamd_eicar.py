import io
import os
import socket
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from testcontainers.core.container import DockerContainer

from motionile.engine.safety import MalwareResult
from motionile.engine.safety.malware import ClamdClient, eicar_test_bytes

pytestmark = [pytest.mark.slow]

PINNED_CLAMAV_IMAGE = (
    "clamav/clamav:1.5.4-debian@sha256:c21aa18cc0a358678255a3dfb343a4555b58f71b97d7b869df8fdf7ea0a5b4b1"
)
CLAMAV_IMAGE = os.environ.get("CLAMAV_IMAGE", PINNED_CLAMAV_IMAGE)
CLAMD_PORT = 3310
STREAM_LIMIT_BYTES = 2 * 1024 * 1024
STARTUP_TIMEOUT_SECONDS = 600
POLL_SECONDS = 2.0


@dataclass(frozen=True)
class ClamdEndpoint:
    host: str
    port: int

    def client(self, *, timeout_seconds: float = 60.0) -> ClamdClient:
        return ClamdClient(self.host, self.port, timeout_seconds)


def answers_ping(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=5) as connection:
            connection.sendall(b"zPING\0")
            return connection.recv(16).startswith(b"PONG")
    except OSError:
        return False


@pytest.fixture(scope="module")
def clamd() -> Iterator[ClamdEndpoint]:
    container = (
        DockerContainer(CLAMAV_IMAGE)
        .with_env("CLAMAV_NO_FRESHCLAMD", "true")
        .with_env("CLAMAV_NO_MILTERD", "true")
        .with_env("CLAMD_CONF_StreamMaxLength", "2M")
        .with_env("CLAMD_CONF_AlertExceedsMax", "yes")
        .with_exposed_ports(CLAMD_PORT)
    )
    with container:
        endpoint = ClamdEndpoint(container.get_container_host_ip(), int(container.get_exposed_port(CLAMD_PORT)))
        deadline = time.monotonic() + STARTUP_TIMEOUT_SECONDS
        while not answers_ping(endpoint.host, endpoint.port):
            if time.monotonic() > deadline:
                pytest.fail("clamd did not answer PING in time")
            time.sleep(POLL_SECONDS)
        yield endpoint


def zipped(name: str, data: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, data)
    return buffer.getvalue()


async def test_clamd_answers_ping_and_reports_its_signature_database(clamd: ClamdEndpoint) -> None:
    client = clamd.client()

    assert await client.ping()
    version = await client.version()

    assert version is not None
    assert version.program.startswith("1.5")
    assert version.database_version is not None
    age = version.signature_age_hours(datetime.now(UTC))
    assert age is not None
    assert age >= 0


async def test_clean_bytes_are_clean(clamd: ClamdEndpoint) -> None:
    assert await clamd.client().scan(b"An ordinary knowledge document about photosynthesis.") == MalwareResult("clean")


async def test_the_eicar_test_file_is_detected(clamd: ClamdEndpoint) -> None:
    result = await clamd.client().scan(eicar_test_bytes())

    assert result.status == "infected"
    assert result.signature is not None
    assert "eicar" in result.signature.lower()


async def test_eicar_inside_a_zip_is_detected(clamd: ClamdEndpoint) -> None:
    result = await clamd.client().scan(zipped("payload.txt", eicar_test_bytes()))

    assert result.status == "infected"


async def test_eicar_in_a_multi_chunk_stream_is_detected(clamd: ClamdEndpoint) -> None:
    client = ClamdClient(clamd.host, clamd.port, 60.0, chunk_bytes=7)

    assert (await client.scan(eicar_test_bytes())).status == "infected"


async def test_streams_above_the_daemon_limit_are_too_large(clamd: ClamdEndpoint) -> None:
    assert await clamd.client().scan(b"\0" * (STREAM_LIMIT_BYTES + 1024 * 1024)) == MalwareResult("too_large")


async def test_a_closed_port_is_unavailable() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    client = ClamdClient("127.0.0.1", port, 5.0)

    assert await client.scan(b"data") == MalwareResult("unavailable")
    assert not await client.ping()
