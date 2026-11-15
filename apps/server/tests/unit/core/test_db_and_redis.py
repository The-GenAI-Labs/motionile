import ssl
from datetime import timedelta
from pathlib import Path
from typing import Any, ClassVar
from uuid import UUID

import pytest
from fakeredis.aioredis import FakeRedis
from pydantic import SecretStr
from redis.asyncio.connection import SSLConnection
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase, Mapped

from motionile.core.config import DatabaseSettings, RedisSettings
from motionile.core.db import (
    AFTER_COMMIT_KEY,
    NAMING_CONVENTION,
    Base,
    CreatedAtMixin,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    after_commit,
    connect_arguments,
    create_engine,
    run_after_commit,
)
from motionile.core.ids import is_uuid7
from motionile.core.redis import MissingTTLError, RedisKeyBuilder, RedisStore, create_redis_client


class IsolatedBase(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    type_annotation_map: ClassVar[dict[Any, Any]] = Base.type_annotation_map


class Widget(UUIDPrimaryKeyMixin, TimestampMixin, SoftDeleteMixin, IsolatedBase):
    __tablename__ = "widgets_for_tests"

    name: Mapped[str]
    payload: Mapped[bytes]


class Entry(UUIDPrimaryKeyMixin, CreatedAtMixin, IsolatedBase):
    __tablename__ = "entries_for_tests"


def test_metadata_uses_naming_convention() -> None:
    assert dict(Base.metadata.naming_convention) | NAMING_CONVENTION == dict(Base.metadata.naming_convention)


def test_mixins_define_standard_columns() -> None:
    columns = Widget.__table__.c

    assert columns.id.primary_key
    assert columns.created_at.server_default is not None
    assert columns.updated_at.onupdate is not None
    assert columns.deleted_at.nullable
    assert str(columns.name.type) == "TEXT"
    assert columns.payload.type.python_type is bytes
    assert "updated_at" not in Entry.__table__.c


def test_primary_key_default_generates_uuid7() -> None:
    default = Widget.__table__.c.id.default
    assert default is not None
    generated = default.arg(None)

    assert isinstance(generated, UUID)
    assert is_uuid7(generated)


def test_create_engine_applies_pool_and_driver_settings() -> None:
    settings = DatabaseSettings(url="postgresql://u:p@db.example/app", pool_size=3, statement_cache_size=0)

    engine = create_engine(settings, application_name="motionile-test")

    assert engine.url.drivername == "postgresql+asyncpg"
    assert "Pool size: 3" in engine.pool.status()


def test_create_engine_uses_direct_url_when_asked() -> None:
    settings = DatabaseSettings(url="postgresql://pooled/app", direct_url="postgresql://direct/app")

    assert create_engine(settings, application_name="x", direct=True).url.host == "direct"


def test_connect_arguments_carry_a_verifying_context_only_for_verify_full() -> None:
    verified = DatabaseSettings(url="postgresql://u@db.example/app?sslmode=verify-full")
    required = DatabaseSettings(url="postgresql://u@db.example/app?sslmode=require")

    context = connect_arguments(verified, application_name="x")["ssl"]

    assert isinstance(context, ssl.SSLContext)
    assert context.check_hostname
    assert "ssl" not in connect_arguments(required, application_name="x")
    assert create_engine(verified, application_name="x").url.query == {}


class FakeSession:
    def __init__(self) -> None:
        self.info: dict[str, object] = {}


async def test_after_commit_callbacks_run_in_order_and_isolate_failures() -> None:
    session = FakeSession()
    calls: list[str] = []

    async def first() -> None:
        calls.append("first")

    async def failing() -> None:
        calls.append("failing")
        message = "boom"
        raise RuntimeError(message)

    async def last() -> None:
        calls.append("last")

    for callback in (first, failing, last):
        after_commit(session, callback)  # type: ignore[arg-type]
    await run_after_commit(session)  # type: ignore[arg-type]

    assert calls == ["first", "failing", "last"]
    assert AFTER_COMMIT_KEY not in session.info


def test_redis_key_builder_requires_namespace_and_parts() -> None:
    keys = RedisKeyBuilder("mo")

    assert keys.key("ratelimit.auth", "abc", 1) == "mo:ratelimit.auth:abc:1"
    with pytest.raises(ValueError, match="namespace"):
        keys.key("Bad Namespace", "x")
    with pytest.raises(ValueError, match="at least one part"):
        keys.key("otp")
    with pytest.raises(ValueError, match="part"):
        keys.key("otp", "has space")


class RecordingRedis:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...], dict[str, object]]] = []

    async def set(self, *args: object, **kwargs: object) -> bool:
        self.calls.append(("set", args, kwargs))
        return True


@pytest.mark.parametrize("ttl", [timedelta(0), timedelta(seconds=-1)])
async def test_redis_store_rejects_writes_without_ttl(ttl: timedelta) -> None:
    store = RedisStore(RecordingRedis(), RedisKeyBuilder("mo"))  # type: ignore[arg-type]

    with pytest.raises(MissingTTLError):
        await store.set("mo:x:y", "v", ttl=ttl)
    with pytest.raises(MissingTTLError):
        await store.set_if_absent("mo:x:y", "v", ttl=ttl)
    with pytest.raises(MissingTTLError):
        await store.increment("mo:x:y", ttl=ttl)


async def test_redis_store_passes_ttl_in_milliseconds() -> None:
    redis = RecordingRedis()
    store = RedisStore(redis, RedisKeyBuilder("mo"))  # type: ignore[arg-type]

    await store.set("mo:x:y", "v", ttl=timedelta(seconds=2))
    assert await store.set_if_absent("mo:x:y", "v", ttl=timedelta(milliseconds=1500))

    assert redis.calls[0][2] == {"px": 2000}
    assert redis.calls[1][2] == {"px": 1500, "nx": True}


async def test_redis_store_reports_the_remaining_ttl_of_a_counter() -> None:
    store = RedisStore(FakeRedis(), RedisKeyBuilder("mo"))

    await store.increment("mo:x:counter", ttl=timedelta(hours=1))

    remaining = await store.remaining_ttl("mo:x:counter")
    assert remaining is not None
    assert timedelta(minutes=59) < remaining <= timedelta(hours=1)
    assert await store.remaining_ttl("mo:x:missing") is None


def test_create_redis_client_parses_url() -> None:
    client = create_redis_client(RedisSettings(url="rediss://user:p%40ss@cache.internal:6380/2"))
    options = client.connection_pool.connection_kwargs

    assert options["host"] == "cache.internal"
    assert options["port"] == 6380
    assert options["db"] == 2
    assert options["username"] == "user"
    assert options["password"] == "p@ss"  # noqa: S105


def test_create_redis_client_verifies_the_server_certificate_over_tls(tmp_path: Path) -> None:
    ca_bundle = tmp_path / "ca.pem"
    ca_bundle.write_text("placeholder", encoding="utf-8")
    settings = RedisSettings(url="rediss://cache.internal:6379/0", ca_cert_path=ca_bundle)

    pool = create_redis_client(settings).connection_pool
    options = pool.connection_kwargs

    assert issubclass(pool.connection_class, SSLConnection)
    assert options["ssl_cert_reqs"] == ssl.CERT_REQUIRED
    assert options["ssl_check_hostname"] is True
    assert options["ssl_ca_certs"] == str(ca_bundle)
    assert options["ssl_min_version"] == ssl.TLSVersion.TLSv1_2


def test_create_redis_client_uses_the_system_trust_store_without_a_ca_path() -> None:
    pool = create_redis_client(RedisSettings(url="rediss://cache.internal:6379/0")).connection_pool

    assert issubclass(pool.connection_class, SSLConnection)
    assert pool.connection_kwargs["ssl_ca_certs"] is None


def test_create_redis_client_stays_plain_for_redis_urls() -> None:
    pool = create_redis_client(RedisSettings(url="redis://redis:6379/0")).connection_pool

    assert not issubclass(pool.connection_class, SSLConnection)
    assert "ssl_cert_reqs" not in pool.connection_kwargs


def test_create_redis_client_sends_the_auth_token_when_the_url_has_no_password() -> None:
    token = "t" * 24
    settings = RedisSettings(url="rediss://cache.internal:6379/0", auth_token=SecretStr(token))

    options = create_redis_client(settings).connection_pool.connection_kwargs

    assert options["password"] == token
    assert options["username"] is None


def test_create_redis_client_prefers_the_password_in_the_url() -> None:
    settings = RedisSettings(url="rediss://:from-url@cache.internal:6379/0", auth_token=SecretStr("x" * 32))

    assert create_redis_client(settings).connection_pool.connection_kwargs["password"] == "from-url"  # noqa: S105
