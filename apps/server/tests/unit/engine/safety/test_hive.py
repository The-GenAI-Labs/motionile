import hashlib
import ipaddress
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import orjson
import pytest
from pydantic import SecretStr

from motionile.core.config import OutboundHttpSettings
from motionile.core.http.safe_client import IPAddress, SafeHttpClient
from motionile.engine.safety import ChildSafetyResult, ClassifierVerdict, HashMatchVerdict, ScanContext, SubjectType
from motionile.engine.safety.child_safety import (
    HIVE_HOST,
    HiveConfig,
    HiveCsamScanner,
    callback_signature,
    callback_url,
    parse_callback,
    verify_callback_signature,
)

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures" / "safety" / "hive"
CORRELATION_ID = "hive-test-correlation-0000000000000000"
TASK_ID = "dd52c0d0-9ec7-11ea-98a3-4b92424b8366"
CHECKED_AT = datetime(2026, 11, 6, 9, 0, tzinfo=UTC)
IMAGE = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
IMAGE_SHA256 = hashlib.sha256(IMAGE).hexdigest()
CONTEXT = ScanContext(SubjectType.AVATAR, UUID("0199eb00-0000-7000-8000-000000000001"))
CALLBACK_BASE = "https://api.motionile.test/v1/safety/child-safety/hive"
CRLF = bytes((13, 10))
CONFIG = HiveConfig(
    api_key=SecretStr("hive-project-key"),
    callback_secret=SecretStr("c" * 48),
    callback_base_url=CALLBACK_BASE,
    result_timeout_seconds=5.0,
)


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def parse(
    body: bytes, config: HiveConfig = CONFIG, *, correlation_id: str = CORRELATION_ID, task_id: str | None = TASK_ID
) -> ChildSafetyResult:
    return parse_callback(
        body,
        config=config,
        correlation_id=correlation_id,
        task_id=task_id,
        media_sha256=IMAGE_SHA256,
        checked_at=CHECKED_AT,
    )


async def public_dns(_host: str, _port: int) -> list[IPAddress]:
    return [ipaddress.ip_address("104.18.0.1")]


@dataclass
class HiveApi:
    responses: list[httpx.Response | Exception]
    requests: list[httpx.Request] = field(default_factory=list[httpx.Request])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@dataclass
class FakeInbox:
    callbacks: dict[str, bytes] = field(default_factory=dict[str, bytes])
    expected: dict[str, int] = field(default_factory=dict[str, int])
    discarded: list[str] = field(default_factory=list[str])
    waited: list[float] = field(default_factory=list[float])

    async def expect(self, correlation_id: str, ttl_seconds: int) -> None:
        self.expected[correlation_id] = ttl_seconds

    async def receive(self, correlation_id: str, timeout_seconds: float) -> bytes | None:
        self.waited.append(timeout_seconds)
        return self.callbacks.get(correlation_id)

    async def discard(self, correlation_id: str) -> None:
        self.discarded.append(correlation_id)


def scanner_for(api: HiveApi, inbox: FakeInbox, config: HiveConfig = CONFIG) -> HiveCsamScanner:
    http = SafeHttpClient(
        OutboundHttpSettings(), resolver=public_dns, allowed_hosts=(HIVE_HOST,), transport=httpx.MockTransport(api)
    )
    return HiveCsamScanner(config, http, inbox, now=lambda: CHECKED_AT, correlation_ids=lambda: CORRELATION_ID)


def submission() -> httpx.Response:
    return httpx.Response(200, content=fixture("submission.json"))


def form_fields(request: httpx.Request) -> dict[str, tuple[str | None, bytes]]:
    boundary = request.headers["content-type"].split("boundary=", 1)[1].encode()
    fields: dict[str, tuple[str | None, bytes]] = {}
    for part in request.content.split(b"--" + boundary)[1:-1]:
        head, _, body = part.removeprefix(CRLF).partition(CRLF + CRLF)
        name = re.search(rb'name="([^"]+)"', head)
        content_type = re.search(rb"Content-Type: (\S+)", head)
        assert name is not None
        fields[name.group(1).decode()] = (
            content_type.group(1).decode() if content_type is not None else None,
            body.removesuffix(CRLF),
        )
    return fields


type Mutation = Callable[[dict[str, Any]], None]


def other_metadata(body: dict[str, Any]) -> None:
    body["metadata"] = "another-correlation-id-000000000000000"


def other_task(body: dict[str, Any]) -> None:
    body["id"] = "another-task"


def failed_status(body: dict[str, Any]) -> None:
    body["status"][0]["status"] = {"code": 500, "message": "ERROR"}


def missing_response(body: dict[str, Any]) -> None:
    del body["status"][0]["response"]


def empty_status(body: dict[str, Any]) -> None:
    body["status"] = []


def missing_file(body: dict[str, Any]) -> None:
    del body["status"][0]["response"]["output"]["file"]


def test_callback_signatures_verify_only_for_their_correlation_id() -> None:
    signature = callback_signature(CONFIG.callback_secret, CORRELATION_ID)

    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", signature)
    assert verify_callback_signature(CONFIG.callback_secret, CORRELATION_ID, signature)
    assert not verify_callback_signature(CONFIG.callback_secret, CORRELATION_ID[:-1] + "1", signature)
    assert not verify_callback_signature(SecretStr("d" * 48), CORRELATION_ID, signature)
    assert not verify_callback_signature(CONFIG.callback_secret, "short", signature)
    assert not verify_callback_signature(CONFIG.callback_secret, CORRELATION_ID, signature + "=")


def test_the_callback_url_carries_the_correlation_id_and_its_signature() -> None:
    url = callback_url(CONFIG, CORRELATION_ID)

    assert url == f"{CALLBACK_BASE}/{CORRELATION_ID}/{callback_signature(CONFIG.callback_secret, CORRELATION_ID)}"


def test_a_documented_hash_match_is_a_match_with_its_source() -> None:
    result = parse(fixture("hash_match.json"))

    assert result.hash_verdict is HashMatchVerdict.MATCH
    assert result.is_match
    assert result.classifier_verdict is ClassifierVerdict.UNSCORABLE
    assert len(result.matches) == 1
    match = result.matches[0]
    assert (match.hash_type, match.hash_set, match.match_kind) == ("saferhashv0", "ncmec", "csam")
    assert (match.distance, match.source_reference) == (45, "source-0001")
    assert result.provider_request_id == TASK_ID
    assert result.media_sha256 == IMAGE_SHA256


def test_matches_against_thorns_test_hash_set_are_ignored_unless_honoured() -> None:
    ignored = parse(fixture("hash_match_test_set.json"))
    honoured = parse(fixture("hash_match_test_set.json"), replace(CONFIG, honour_test_hash_set=True))

    assert ignored.hash_verdict is HashMatchVerdict.NO_MATCH
    assert ignored.classifier_verdict is ClassifierVerdict.UNSCORABLE
    assert not ignored.is_match
    assert honoured.hash_verdict is HashMatchVerdict.MATCH


def test_a_classifier_positive_is_suspected_csam_with_scores() -> None:
    result = parse(fixture("classifier_positive.json"))

    assert result.hash_verdict is HashMatchVerdict.NO_MATCH
    assert result.classifier_verdict is ClassifierVerdict.SUSPECTED_CSAM
    assert result.is_match
    assert (result.csam_score, result.adult_score) == (0.98, 0.01)


@pytest.mark.parametrize(
    ("name", "verdict"),
    [
        ("non_pertinent.json", ClassifierVerdict.BENIGN),
        ("pornography.json", ClassifierVerdict.ADULT),
        ("classifier_failed.json", ClassifierVerdict.UNSCORABLE),
    ],
)
def test_classifier_outcomes_without_a_match(name: str, verdict: ClassifierVerdict) -> None:
    result = parse(fixture(name))

    assert result.hash_verdict is HashMatchVerdict.NO_MATCH
    assert result.classifier_verdict is verdict
    assert not result.is_match
    assert not result.is_unavailable


def test_the_csam_threshold_flags_a_score_without_the_reason() -> None:
    body: dict[str, Any] = orjson.loads(fixture("non_pertinent.json"))
    body["status"][0]["response"]["output"]["file"]["classifierPrediction"]["csam_classifier"] = {
        "csam": 0.6,
        "pornography": 0.3,
        "other": 0.1,
    }

    assert parse(orjson.dumps(body)).classifier_verdict is ClassifierVerdict.SUSPECTED_CSAM


@pytest.mark.parametrize(
    "mutate", [other_metadata, other_task, failed_status, missing_response, empty_status, missing_file]
)
def test_inconsistent_or_failed_callbacks_are_unavailable(mutate: Mutation) -> None:
    body: dict[str, Any] = orjson.loads(fixture("hash_match.json"))
    mutate(body)

    result = parse(orjson.dumps(body))

    assert result.is_unavailable
    assert not result.is_match


@pytest.mark.parametrize(
    "body", [b"", b"not json", b"[]", b"{}", b"x" * (256 * 1024 + 1)], ids=["empty", "text", "list", "object", "huge"]
)
def test_malformed_callbacks_are_unavailable(body: bytes) -> None:
    assert parse(body).is_unavailable


async def test_the_scanner_uploads_the_bytes_and_waits_for_the_signed_callback() -> None:
    api = HiveApi([submission()])
    inbox = FakeInbox({CORRELATION_ID: fixture("classifier_positive.json")})

    result = await scanner_for(api, inbox).scan_image(IMAGE, "image/png", CONTEXT)

    assert result.classifier_verdict is ClassifierVerdict.SUSPECTED_CSAM
    request = api.requests[0]
    assert str(request.url) == "https://104.18.0.1/api/v2/task/async"
    assert request.headers["host"] == HIVE_HOST
    assert request.headers["authorization"] == "Token hive-project-key"
    fields = form_fields(request)
    assert fields["media"] == ("image/png", IMAGE)
    assert fields["callback_url"][1].decode() == callback_url(CONFIG, CORRELATION_ID)
    assert fields["metadata"][1].decode() == CORRELATION_ID
    assert set(fields) == {"media", "callback_url", "metadata"}
    assert inbox.expected == {CORRELATION_ID: 65}
    assert inbox.waited == [5.0]
    assert inbox.discarded == [CORRELATION_ID]


async def test_no_callback_in_time_is_unavailable() -> None:
    inbox = FakeInbox()

    result = await scanner_for(HiveApi([submission()]), inbox).scan_image(IMAGE, "image/png", CONTEXT)

    assert result.is_unavailable
    assert result.provider == "hive"
    assert inbox.discarded == [CORRELATION_ID]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, content=b"{}"),
        httpx.Response(400, content=b'{"return_code": 400, "message": "Invalid Auth Method."}'),
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, content=b'{"message": "We received your task."}'),
        httpx.ConnectError("refused"),
    ],
)
async def test_failed_submissions_are_unavailable_without_waiting(response: httpx.Response | Exception) -> None:
    inbox = FakeInbox({CORRELATION_ID: fixture("non_pertinent.json")})

    result = await scanner_for(HiveApi([response]), inbox).scan_image(IMAGE, "image/png", CONTEXT)

    assert result.is_unavailable
    assert inbox.waited == []
    assert inbox.discarded == [CORRELATION_ID]


@pytest.mark.parametrize(("data", "media_type"), [(IMAGE, "image/svg+xml"), (b"", "image/png"), (IMAGE, "video/mp4")])
async def test_unsupported_media_is_unavailable_without_a_request(data: bytes, media_type: str) -> None:
    api = HiveApi([])

    result = await scanner_for(api, FakeInbox()).scan_image(data, media_type, CONTEXT)

    assert result.is_unavailable
    assert api.requests == []


async def test_uploads_above_the_limit_are_unavailable_without_a_request() -> None:
    api = HiveApi([])
    config = replace(CONFIG, max_upload_bytes=8)

    assert (await scanner_for(api, FakeInbox(), config).scan_image(IMAGE, "image/png", CONTEXT)).is_unavailable
    assert api.requests == []


@dataclass
class BrokenInbox(FakeInbox):
    async def expect(self, correlation_id: str, ttl_seconds: int) -> None:  # noqa: ARG002
        raise ConnectionError(correlation_id)

    async def discard(self, correlation_id: str) -> None:
        raise ConnectionError(correlation_id)


async def test_an_inbox_failure_never_raises() -> None:
    api = HiveApi([])

    result = await scanner_for(api, BrokenInbox()).scan_image(IMAGE, "image/png", CONTEXT)

    assert result.is_unavailable
    assert api.requests == []


@pytest.mark.parametrize(
    "options",
    [
        {"callback_base_url": "http://api.motionile.test/hive"},
        {"callback_base_url": "https://api.motionile.test/hive/"},
        {"csam_threshold": 0.0},
        {"adult_threshold": 1.5},
        {"result_timeout_seconds": 0.0},
    ],
)
def test_invalid_configuration_is_refused(options: dict[str, str | float]) -> None:
    with pytest.raises(ValueError, match="Hive"):
        replace(CONFIG, **options)
