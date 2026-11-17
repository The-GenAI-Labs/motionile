import io
from collections.abc import AsyncIterator, Sequence
from fnmatch import fnmatchcase
from types import SimpleNamespace
from typing import TextIO, cast
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis

from motionile.core.redis import RedisKeyBuilder, RedisStore
from motionile.modules.auth import MfaService
from motionile.modules.auth.mfa_tickets import MfaTickets
from motionile.modules.auth.service import AuthService
from motionile.modules.integrations.cache import API_KEY_DENIED_NAMESPACE, GRANT_DENIED_NAMESPACE, JTI_DENIED_NAMESPACE
from motionile.modules.integrations.client_assertions import JTI_NAMESPACE as ASSERTION_JTI_NAMESPACE
from motionile.modules.studio.adapters import ASSET_QUOTA_NAMESPACE
from motionile.modules.users.limits import LIMIT_NAMESPACE
from motionile.scripts import copy_redis_state
from motionile.scripts.copy_redis_state import (
    BATCH_SIZE,
    EXIT_USAGE,
    SECURITY_NAMESPACES,
    StoredKey,
    UsageError,
    connections,
    copy_namespace,
    copy_security_state,
    main,
)

TOKEN = "t" * 64


class MemorySource:
    def __init__(self, entries: Sequence[StoredKey]) -> None:
        self.entries = {entry.key: entry for entry in entries}
        self.batches: list[int] = []

    async def scan(self, pattern: str) -> AsyncIterator[bytes]:
        for key in self.entries:
            if fnmatchcase(key.decode(), pattern):
                yield key

    async def read(self, keys: Sequence[bytes]) -> list[StoredKey]:
        self.batches.append(len(keys))
        return [self.entries[key] for key in keys]


class MemoryTarget:
    def __init__(self, existing: Sequence[bytes] = ()) -> None:
        self.stored: dict[bytes, StoredKey] = {}
        self.existing = set(existing)

    async def write(self, entries: Sequence[StoredKey]) -> list[bool]:
        results: list[bool] = []
        for entry in entries:
            if entry.key in self.existing or entry.key in self.stored:
                results.append(False)
            else:
                self.stored[entry.key] = entry
                results.append(True)
        return results


def string_key(key: str, ttl: int, value: bytes = b"1") -> StoredKey:
    return StoredKey(key=key.encode(), kind="string", ttl_milliseconds=ttl, value=value)


def test_the_copied_namespaces_match_the_code_that_writes_them() -> None:
    for namespace in (
        GRANT_DENIED_NAMESPACE,
        JTI_DENIED_NAMESPACE,
        API_KEY_DENIED_NAMESPACE,
        LIMIT_NAMESPACE,
        ASSERTION_JTI_NAMESPACE,
        ASSET_QUOTA_NAMESPACE,
    ):
        assert namespace in SECURITY_NAMESPACES
    assert {"auth.revoked", "auth.lockout", "auth.failures", "ratelimit"} <= set(SECURITY_NAMESPACES)
    assert "integrations.grant" not in SECURITY_NAMESPACES


def test_the_copied_namespaces_cover_every_mfa_key_the_auth_module_writes() -> None:
    store = RedisStore(FakeRedis(), RedisKeyBuilder("mo"))
    tickets = MfaTickets(store)
    auth = cast("AuthService", SimpleNamespace(runtime=None, resources=SimpleNamespace(redis_store=store)))
    written = (
        tickets.ticket_key("ticket"),
        tickets.attempts_key("ticket"),
        MfaService(auth).failures_key(UUID(int=1)),
    )

    assert {key.split(":")[1] for key in written} == {"auth.mfa_ticket", "auth.mfa_attempts", "auth.mfa_failures"}
    for key in written:
        assert key.split(":")[1] in SECURITY_NAMESPACES


async def test_it_copies_strings_and_sorted_sets_with_their_remaining_ttl() -> None:
    window = StoredKey(
        key=b"mo:ratelimit:auth.login:0:abc",
        kind="zset",
        ttl_milliseconds=59_000,
        members=((b"m1", b"1731650000000"), (b"m2", b"1731650000100")),
    )
    source = MemorySource([string_key("mo:auth.revoked:family", 900_000), window])
    target = MemoryTarget()

    output = io.StringIO()
    reports = await copy_security_state(source, target, "mo", output)

    assert target.stored[b"mo:auth.revoked:family"].ttl_milliseconds == 900_000
    assert target.stored[b"mo:ratelimit:auth.login:0:abc"].members == window.members
    copied = {report.namespace: report.copied for report in reports}
    assert copied["auth.revoked"] == 1
    assert copied["ratelimit"] == 1
    assert "auth.revoked: copied=1 present=0 expired=0 without_ttl=0 unsupported=0" in output.getvalue()


async def test_it_never_overwrites_a_key_the_target_already_has() -> None:
    source = MemorySource([string_key("mo:users.limit:u1", 60_000, b'{"until":"x"}')])
    target = MemoryTarget(existing=[b"mo:users.limit:u1"])

    report = await copy_namespace(source, target, "mo", "users.limit")

    assert report.copied == 0
    assert report.present == 1
    assert target.stored == {}


async def test_it_skips_expired_keys_keys_without_ttl_and_counts_unsupported_types() -> None:
    source = MemorySource(
        [
            StoredKey(key=b"mo:auth.lockout:a", kind="none", ttl_milliseconds=-2),
            string_key("mo:auth.lockout:b", -1),
            StoredKey(key=b"mo:auth.lockout:c", kind="other", ttl_milliseconds=5_000),
            string_key("mo:auth.lockout:d", 5_000),
        ]
    )
    target = MemoryTarget()

    report = await copy_namespace(source, target, "mo", "auth.lockout")

    assert (report.copied, report.expired, report.without_ttl, report.unsupported) == (1, 1, 1, 1)
    assert list(target.stored) == [b"mo:auth.lockout:d"]


async def test_it_reads_only_its_own_prefix_and_namespace() -> None:
    source = MemorySource([string_key("mo:auth.revoked:a", 1_000), string_key("other:auth.revoked:b", 1_000)])
    target = MemoryTarget()

    await copy_namespace(source, target, "mo", "auth.revoked")

    assert list(target.stored) == [b"mo:auth.revoked:a"]


async def test_it_reads_in_bounded_batches() -> None:
    source = MemorySource([string_key(f"mo:auth.failures:{index}", 1_000) for index in range(BATCH_SIZE + 5)])
    target = MemoryTarget()

    report = await copy_namespace(source, target, "mo", "auth.failures")

    assert report.copied == BATCH_SIZE + 5
    assert source.batches == [BATCH_SIZE, 5]


def test_connections_take_secrets_from_standard_input_only() -> None:
    settings = connections(
        "redis://redis:6379/0", "rediss://cache.internal:6379/0", None, io.StringIO(f"source-pass\n{TOKEN}\n")
    )

    assert settings.target.auth_token is not None
    assert settings.target.auth_token.get_secret_value() == TOKEN
    assert settings.target.uses_tls
    assert settings.source.url == "redis://:source-pass@redis:6379/0"


@pytest.mark.parametrize(
    ("source", "target", "message"),
    [
        ("redis://redis:6379/0", "redis://cache.internal:6379/0", "rediss://"),
        ("redis://redis:6379/0", f"rediss://:{TOKEN}@cache.internal:6379/0", "credentials"),
        ("redis://:pw@redis:6379/0", "rediss://cache.internal:6379/0", "credentials"),
        ("redis://cache.internal:6379/0", "rediss://cache.internal:6379/0", "same server"),
    ],
)
def test_connections_refuse_unsafe_urls(source: str, target: str, message: str) -> None:
    with pytest.raises(UsageError, match=message):
        connections(source, target, None, io.StringIO(f"pw\n{TOKEN}\n"))


@pytest.mark.parametrize("secrets", ["pw\n", "pw\n\n"])
def test_connections_require_the_target_token(secrets: str) -> None:
    with pytest.raises(UsageError, match="AUTH token"):
        connections("redis://redis:6379/0", "rediss://cache.internal:6379/0", None, io.StringIO(secrets))


def test_an_invalid_token_is_refused_without_echoing_it(capsys: pytest.CaptureFixture[str]) -> None:
    unusable = "has space in the token value"

    code = main(["--target-url", "rediss://cache.internal:6379/0"], io.StringIO(f"pw\n{unusable}\n"))

    captured = capsys.readouterr()
    assert code == EXIT_USAGE
    assert "auth_token" in captured.err
    assert unusable not in captured.out + captured.err


def test_main_refuses_an_invalid_prefix(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--target-url", "rediss://cache.internal:6379/0", "--prefix", "Bad*"], io.StringIO(f"\n{TOKEN}\n"))

    assert code == EXIT_USAGE
    assert "prefix" in capsys.readouterr().err


def test_main_runs_the_copy_with_the_parsed_settings_and_returns_its_exit_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_run(settings: copy_redis_state.Connections, prefix: str, output: TextIO) -> int:
        assert output is not None
        assert prefix == "mo"
        assert settings.target.uses_tls
        return copy_redis_state.EXIT_FAILED

    monkeypatch.setattr(copy_redis_state, "run", fake_run)

    assert main(["--target-url", "rediss://cache.internal:6379/0"], io.StringIO(f"\n{TOKEN}\n")) == 1
