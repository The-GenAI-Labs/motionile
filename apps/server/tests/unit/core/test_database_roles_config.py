import pytest
from pydantic import SecretStr, ValidationError
from tests.fakes.settings import ENCRYPTION_KEY, STRONG_SECRET, deployed_provenance

from motionile.core.config import (
    AppEnv,
    AppRole,
    AppSettings,
    DatabaseSettings,
    ElevenLabsSettings,
    EncryptionSettings,
    MediaDeliveryMode,
    MediaSettings,
    ProvidersMode,
    RateLimitSettings,
    RedisSettings,
    Settings,
    StorageSettings,
)

RUNTIME_URL = "postgresql://motionile_app:pw@db.internal/motionile?sslmode=verify-full"
OWNER_URL = "postgresql://motionile:owner-pw@db.internal/motionile?sslmode=verify-full"


def deployed_render_worker(database: DatabaseSettings) -> Settings:
    return Settings(
        app=AppSettings(env=AppEnv.PRODUCTION, providers_mode=ProvidersMode.LIVE, role=AppRole.RENDER_WORKER),
        elevenlabs=ElevenLabsSettings(api_key=STRONG_SECRET),
        media=MediaSettings(delivery_mode=MediaDeliveryMode.PRESIGNED),
        database=database,
        redis=RedisSettings(url="rediss://:secret@redis.internal:6379/0"),
        encryption=EncryptionSettings(keys={1: ENCRYPTION_KEY}),
        storage=StorageSettings(bucket="motionile-production"),
        rate_limit=RateLimitSettings(enabled=False),
        provenance=deployed_provenance(),
    )


def test_the_owner_url_is_used_only_for_migrations_and_never_by_runtime_connections() -> None:
    database = DatabaseSettings(url=RUNTIME_URL, direct_url=RUNTIME_URL, migration_url=SecretStr(OWNER_URL))

    assert database.sqlalchemy_migration_url.startswith("postgresql+psycopg://motionile:owner-pw@")
    assert database.libpq_direct_url.startswith("postgresql://motionile_app:")
    assert database.direct_async_url.startswith("postgresql+asyncpg://motionile_app:")
    assert database.owner_user_name == "motionile"
    assert database.runtime_user_names == frozenset({"motionile_app"})
    assert "owner-pw" not in repr(database)


def test_without_a_migration_url_migrations_fall_back_to_the_direct_connection() -> None:
    database = DatabaseSettings(url="postgresql://app@pooled/motionile", direct_url="postgresql://app@direct/motionile")

    assert database.owner_url == "postgresql://app@direct/motionile"
    assert database.role_problems(migrator=False) == []


def test_the_migration_url_must_be_a_postgres_url() -> None:
    with pytest.raises(ValidationError, match="postgresql://"):
        DatabaseSettings(migration_url=SecretStr("mysql://owner@db/motionile"))


def test_a_blank_migration_url_counts_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_MIGRATION_URL", "")

    assert DatabaseSettings().migration_url is None


def test_a_runtime_process_refuses_the_owner_credentials() -> None:
    database = DatabaseSettings(url=RUNTIME_URL, migration_url=SecretStr(OWNER_URL))

    assert database.role_problems(migrator=False) == [
        "DATABASE_MIGRATION_URL is only for APP_ROLE=migrator; runtime processes use the DML-only role"
    ]


def test_the_migrator_requires_an_owner_url_that_differs_from_the_runtime_role() -> None:
    missing = DatabaseSettings(url=RUNTIME_URL)
    same_role = DatabaseSettings(url=OWNER_URL, migration_url=SecretStr(OWNER_URL))
    separated = DatabaseSettings(url=RUNTIME_URL, direct_url=RUNTIME_URL, migration_url=SecretStr(OWNER_URL))

    assert missing.role_problems(migrator=True) == ["DATABASE_MIGRATION_URL must be set for APP_ROLE=migrator"]
    assert same_role.role_problems(migrator=True) == [
        "DATABASE_URL and DATABASE_DIRECT_URL must connect as the DML-only runtime role, not the owner"
    ]
    assert separated.role_problems(migrator=True) == []


def test_a_deployed_render_worker_with_the_owner_url_refuses_to_start() -> None:
    with pytest.raises(ValidationError, match="DATABASE_MIGRATION_URL is only for APP_ROLE=migrator"):
        deployed_render_worker(DatabaseSettings(url=RUNTIME_URL, migration_url=SecretStr(OWNER_URL)))


def test_a_deployed_render_worker_on_the_runtime_role_starts() -> None:
    assert deployed_render_worker(DatabaseSettings(url=RUNTIME_URL)).deployment_problems() == []


def test_a_deployed_migrator_passes_every_check_of_a_service() -> None:
    worker = deployed_render_worker(DatabaseSettings(url=RUNTIME_URL))
    owner_database = DatabaseSettings(url=RUNTIME_URL, direct_url=RUNTIME_URL, migration_url=SecretStr(OWNER_URL))

    def production(role: AppRole) -> AppSettings:
        return AppSettings(env=AppEnv.PRODUCTION, providers_mode=ProvidersMode.LIVE, role=role)

    migrator = worker.model_copy(update={"app": production(AppRole.MIGRATOR), "database": owner_database})
    service = worker.model_copy(update={"app": production(AppRole.SERVICE)})
    service_problems = set(service.deployment_problems())

    assert {"AI_ANTHROPIC_API_KEY must be set", "AUTH_COOKIE_DOMAIN must be set"} <= service_problems
    assert service_problems <= set(migrator.deployment_problems())


def test_the_owner_url_must_verify_the_server_certificate_too() -> None:
    database = DatabaseSettings(
        url=RUNTIME_URL, migration_url=SecretStr("postgresql://motionile@db.internal/motionile?sslmode=require")
    )

    assert not database.verifies_server_certificates
