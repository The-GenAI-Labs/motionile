import argparse
import asyncio
import re
import sys
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, Protocol, TextIO, cast
from urllib.parse import quote, urlsplit, urlunsplit

from pydantic import SecretStr, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from motionile.core.config import RedisSettings
from motionile.core.redis import create_redis_client

SECURITY_NAMESPACES: Final = (
    "auth.revoked",
    "auth.lockout",
    "auth.failures",
    "auth.mfa_failures",
    "auth.mfa_attempts",
    "auth.mfa_ticket",
    "integrations.grant_denied",
    "integrations.jti_denied",
    "integrations.api_key_denied",
    "integrations.assertion_jti",
    "users.limit",
    "studio.asset_starts",
    "ratelimit",
)
DEFAULT_SOURCE_URL: Final = "redis://redis:6379/0"
DEFAULT_PREFIX: Final = "mo"
PREFIX_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]{0,15}$")
BATCH_SIZE: Final = 200
SCAN_COUNT: Final = 500
NO_EXPIRY: Final = -1
MISSING_KEY: Final = -2
REPLY_WITH_PAYLOAD: Final = 3
EXIT_FAILED: Final = 1
EXIT_USAGE: Final = 2

SCAN_SCRIPT: Final = """
return redis.call('SCAN', ARGV[1], 'MATCH', ARGV[2], 'COUNT', ARGV[3])
"""

READ_KEY_SCRIPT: Final = """
local kind = redis.call('TYPE', KEYS[1])['ok']
local ttl = redis.call('PTTL', KEYS[1])
if kind == 'string' then
  return {kind, ttl, redis.call('GET', KEYS[1])}
end
if kind == 'zset' then
  return {kind, ttl, redis.call('ZRANGE', KEYS[1], 0, -1, 'WITHSCORES')}
end
return {kind, ttl}
"""

WRITE_SORTED_SET_SCRIPT: Final = """
if redis.call('EXISTS', KEYS[1]) == 1 then
  return 0
end
for index = 2, #ARGV, 2 do
  redis.call('ZADD', KEYS[1], ARGV[index], ARGV[index + 1])
end
redis.call('PEXPIRE', KEYS[1], ARGV[1])
return 1
"""

type KeyKind = Literal["string", "zset", "none", "other"]


@dataclass(frozen=True, slots=True)
class StoredKey:
    key: bytes
    kind: KeyKind
    ttl_milliseconds: int
    value: bytes = b""
    members: tuple[tuple[bytes, bytes], ...] = ()

    @property
    def copyable(self) -> bool:
        return self.kind in ("string", "zset") and self.ttl_milliseconds > 0


@dataclass(slots=True)
class NamespaceReport:
    namespace: str
    copied: int = 0
    present: int = 0
    expired: int = 0
    without_ttl: int = 0
    unsupported: int = 0

    def line(self) -> str:
        return (
            f"{self.namespace}: copied={self.copied} present={self.present} expired={self.expired} "
            f"without_ttl={self.without_ttl} unsupported={self.unsupported}"
        )


class StateSource(Protocol):
    def scan(self, pattern: str) -> AsyncIterator[bytes]: ...

    async def read(self, keys: Sequence[bytes]) -> list[StoredKey]: ...


class StateTarget(Protocol):
    async def write(self, entries: Sequence[StoredKey]) -> list[bool]: ...


def _kind(raw: object) -> KeyKind:
    name = raw.decode() if isinstance(raw, bytes) else str(raw)
    if name in ("string", "zset", "none"):
        return cast("KeyKind", name)
    return "other"


def _stored_key(key: bytes, reply: object) -> StoredKey:
    parts = cast("list[object]", reply)
    kind = _kind(parts[0])
    ttl = int(cast("int", parts[1]))
    if kind == "string" and len(parts) >= REPLY_WITH_PAYLOAD:
        return StoredKey(key=key, kind=kind, ttl_milliseconds=ttl, value=cast("bytes", parts[2]))
    if kind == "zset" and len(parts) >= REPLY_WITH_PAYLOAD:
        flat = cast("list[bytes]", parts[2])
        members = tuple((flat[index], flat[index + 1]) for index in range(0, len(flat), 2))
        return StoredKey(key=key, kind=kind, ttl_milliseconds=ttl, members=members)
    return StoredKey(key=key, kind=kind, ttl_milliseconds=ttl)


class RedisStateSource:
    def __init__(self, client: Redis) -> None:
        self._client = client

    async def scan(self, pattern: str) -> AsyncIterator[bytes]:
        cursor = 0
        while True:
            pipeline = self._client.pipeline(transaction=False)
            pipeline.eval(SCAN_SCRIPT, 0, cursor, pattern, SCAN_COUNT)
            replies = cast("list[list[object]]", await pipeline.execute())
            next_cursor, keys = cast("bytes", replies[0][0]), cast("list[bytes]", replies[0][1])
            for key in keys:
                yield key
            cursor = int(next_cursor)
            if cursor == 0:
                return

    async def read(self, keys: Sequence[bytes]) -> list[StoredKey]:
        pipeline = self._client.pipeline(transaction=False)
        for key in keys:
            pipeline.eval(READ_KEY_SCRIPT, 1, key)
        replies = cast("list[object]", await pipeline.execute())
        return [_stored_key(key, reply) for key, reply in zip(keys, replies, strict=True)]


class RedisStateTarget:
    def __init__(self, client: Redis) -> None:
        self._client = client

    async def write(self, entries: Sequence[StoredKey]) -> list[bool]:
        pipeline = self._client.pipeline(transaction=False)
        for entry in entries:
            if entry.kind == "string":
                pipeline.set(entry.key, entry.value, px=entry.ttl_milliseconds, nx=True)
            else:
                arguments: list[bytes | int] = [entry.ttl_milliseconds]
                for member, score in entry.members:
                    arguments.extend([score, member])
                pipeline.eval(WRITE_SORTED_SET_SCRIPT, 1, entry.key, *arguments)
        replies = cast("list[object]", await pipeline.execute())
        return [bool(reply) for reply in replies]


async def _copy_batch(source: StateSource, target: StateTarget, keys: Sequence[bytes], report: NamespaceReport) -> None:
    entries = await source.read(keys)
    copyable: list[StoredKey] = []
    for entry in entries:
        if entry.kind == "none" or entry.ttl_milliseconds == MISSING_KEY:
            report.expired += 1
        elif entry.kind == "other":
            report.unsupported += 1
        elif entry.ttl_milliseconds == NO_EXPIRY:
            report.without_ttl += 1
        elif entry.copyable:
            copyable.append(entry)
        else:
            report.expired += 1
    if not copyable:
        return
    for written in await target.write(copyable):
        if written:
            report.copied += 1
        else:
            report.present += 1


async def copy_namespace(source: StateSource, target: StateTarget, prefix: str, namespace: str) -> NamespaceReport:
    report = NamespaceReport(namespace=namespace)
    batch: list[bytes] = []
    async for key in source.scan(f"{prefix}:{namespace}:*"):
        batch.append(key)
        if len(batch) >= BATCH_SIZE:
            await _copy_batch(source, target, batch, report)
            batch = []
    if batch:
        await _copy_batch(source, target, batch, report)
    return report


async def copy_security_state(
    source: StateSource, target: StateTarget, prefix: str, output: TextIO
) -> list[NamespaceReport]:
    reports: list[NamespaceReport] = []
    for namespace in SECURITY_NAMESPACES:
        report = await copy_namespace(source, target, prefix, namespace)
        output.write(report.line() + "\n")
        output.flush()
        reports.append(report)
    return reports


class UsageError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Connections:
    source: RedisSettings
    target: RedisSettings


def _without_credentials(url: str, name: str) -> str:
    parts = urlsplit(url)
    if parts.username or parts.password:
        message = f"{name} must not contain credentials; pass them on standard input"
        raise UsageError(message)
    if not parts.hostname:
        message = f"{name} needs a host"
        raise UsageError(message)
    return url


def _with_password(url: str, password: str) -> str:
    if not password:
        return url
    parts = urlsplit(url)
    location = f":{quote(password, safe='')}@{parts.netloc}"
    return urlunsplit((parts.scheme, location, parts.path, parts.query, parts.fragment))


def connections(source_url: str, target_url: str, ca_file: Path | None, secrets: TextIO) -> Connections:
    if not target_url.startswith("rediss://"):
        message = "the target must be a rediss:// URL"
        raise UsageError(message)
    if not source_url.startswith(("redis://", "rediss://")):
        message = "the source must be a redis:// or rediss:// URL"
        raise UsageError(message)
    _without_credentials(source_url, "the source URL")
    _without_credentials(target_url, "the target URL")
    if urlsplit(source_url).netloc == urlsplit(target_url).netloc:
        message = "the source and the target are the same server"
        raise UsageError(message)
    source_password = secrets.readline().rstrip("\r\n")
    target_token = secrets.readline().rstrip("\r\n")
    if not target_token:
        message = "the target AUTH token is missing from standard input"
        raise UsageError(message)
    try:
        target = RedisSettings(url=target_url, auth_token=SecretStr(target_token), ca_cert_path=ca_file)
        source = RedisSettings(url=_with_password(source_url, source_password), auth_token=None, ca_cert_path=None)
    except ValidationError as error:
        fields = ", ".join(sorted({str(item["loc"][0]) for item in error.errors() if item["loc"]}))
        message = f"invalid connection settings: {fields}"
        raise UsageError(message) from None
    problems = target.tls_problems()
    if problems:
        raise UsageError("; ".join(problems))
    return Connections(source=source, target=target)


async def run(settings: Connections, prefix: str, output: TextIO) -> int:
    source_client = create_redis_client(settings.source)
    target_client = create_redis_client(settings.target)
    try:
        reports = await copy_security_state(
            RedisStateSource(source_client), RedisStateTarget(target_client), prefix, output
        )
    except (RedisError, OSError) as error:
        sys.stderr.write(f"copy failed: {type(error).__name__}\n")
        return EXIT_FAILED
    finally:
        await source_client.aclose()
        await target_client.aclose()
    unsupported = sum(report.unsupported for report in reports)
    if unsupported:
        sys.stderr.write(f"{unsupported} keys have a type this copy does not handle and were not copied\n")
        return EXIT_FAILED
    return 0


def main(argv: list[str] | None = None, secrets: TextIO | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Copy the security state (session revocations, MCP deny keys, account limits, lockouts, "
        "multi-factor counters and tickets, rate-limit windows) from one Redis to another with each key's "
        "remaining time to live, never overwriting a key the target already has. Reads the source password "
        "and the target AUTH token as two lines on standard input."
    )
    parser.add_argument("--source-url", default=DEFAULT_SOURCE_URL)
    parser.add_argument("--target-url", required=True)
    parser.add_argument("--ca-file", type=Path, default=None)
    parser.add_argument("--prefix", default=DEFAULT_PREFIX)
    arguments = parser.parse_args(argv)
    prefix = cast("str", arguments.prefix)
    if not PREFIX_PATTERN.match(prefix):
        sys.stderr.write("invalid key prefix\n")
        return EXIT_USAGE
    try:
        settings = connections(
            cast("str", arguments.source_url),
            cast("str", arguments.target_url),
            cast("Path | None", arguments.ca_file),
            secrets if secrets is not None else sys.stdin,
        )
    except UsageError as error:
        sys.stderr.write(f"{error}\n")
        return EXIT_USAGE
    return asyncio.run(run(settings, prefix, sys.stdout))


if __name__ == "__main__":
    sys.exit(main())
