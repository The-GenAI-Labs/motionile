from dataclasses import dataclass, field
from typing import LiteralString

import pytest
from psycopg import sql
from pydantic import SecretStr

from motionile.core.config import DatabaseSettings
from motionile.scripts import database_roles
from motionile.scripts.database_roles import (
    CURRENT_IDENTITY,
    EXISTING_SCHEMAS,
    LOGIN_ATTRIBUTES,
    ROLE_EXISTS,
    RolePlan,
    RoleSetupError,
    apply,
    grant_statements,
    plan_for,
    revoke,
    revoke_statements,
    runtime_logins,
    verify,
)

PLAN = RolePlan(
    owner="motionile",
    database="motionile",
    group="motionile_runtime",
    logins=("motionile_app",),
    schemas=("public", "langgraph"),
)


@dataclass
class FakeCursor:
    rows: list[tuple[object, ...]]

    async def fetchone(self) -> tuple[object, ...] | None:
        return self.rows[0] if self.rows else None

    async def fetchall(self) -> list[tuple[object, ...]]:
        return self.rows


@dataclass
class FakeConnection:
    roles: dict[str, tuple[bool, bool, bool, bool, bool]] = field(
        default_factory=dict[str, tuple[bool, bool, bool, bool, bool]]
    )
    findings: dict[LiteralString, list[str]] = field(default_factory=dict[LiteralString, list[str]])
    executed: list[str] = field(default_factory=list[str])

    async def execute(self, query: LiteralString | sql.Composed, params: dict[str, object] | None = None) -> FakeCursor:
        if isinstance(query, sql.Composed):
            self.executed.append(query.as_string(None))
            return FakeCursor([])
        role = str((params or {}).get("role", ""))
        if query == CURRENT_IDENTITY:
            return FakeCursor([("motionile", "motionile")])
        if query == EXISTING_SCHEMAS:
            return FakeCursor([("public",), ("langgraph",)])
        if query == ROLE_EXISTS:
            return FakeCursor([(1,)] if role in self.roles else [])
        if query == LOGIN_ATTRIBUTES:
            return FakeCursor([self.roles[role]] if role in self.roles else [])
        return FakeCursor([(name,) for name in self.findings.get(query, [])])


PLAIN = (False, False, False, False, False)


def test_granting_creates_the_group_once_and_covers_existing_and_future_objects() -> None:
    rendered = [statement.as_string(None) for statement in grant_statements(PLAN)]

    assert rendered[0] == (
        "DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'motionile_runtime') "
        'THEN CREATE ROLE "motionile_runtime" NOLOGIN; END IF; END $$'
    )
    assert 'GRANT CONNECT ON DATABASE "motionile" TO "motionile_runtime"' in rendered
    for schema in ("public", "langgraph"):
        assert f'GRANT USAGE ON SCHEMA "{schema}" TO "motionile_runtime"' in rendered
        assert (
            f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "{schema}" TO "motionile_runtime"'
        ) in rendered
        assert (
            f'ALTER DEFAULT PRIVILEGES FOR ROLE "motionile" IN SCHEMA "{schema}" '
            'GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "motionile_runtime"'
        ) in rendered
        assert (
            f'ALTER DEFAULT PRIVILEGES FOR ROLE "motionile" IN SCHEMA "{schema}" '
            'GRANT USAGE, SELECT ON SEQUENCES TO "motionile_runtime"'
        ) in rendered
    assert rendered[-1] == 'GRANT "motionile_runtime" TO "motionile_app"'
    assert not [statement for statement in rendered if "TRUNCATE" in statement or "CREATE ON" in statement]


def test_revoking_undoes_every_grant_and_drops_the_group_only_when_asked() -> None:
    kept = [statement.as_string(None) for statement in revoke_statements(PLAN, drop_group=False)]
    dropped = [statement.as_string(None) for statement in revoke_statements(PLAN, drop_group=True)]

    assert kept[0] == 'REVOKE "motionile_runtime" FROM "motionile_app"'
    assert 'REVOKE ALL ON DATABASE "motionile" FROM "motionile_runtime"' in kept
    assert (
        'ALTER DEFAULT PRIVILEGES FOR ROLE "motionile" IN SCHEMA "langgraph" '
        'REVOKE ALL ON TABLES FROM "motionile_runtime"'
    ) in kept
    assert not [statement for statement in kept if statement.startswith("DROP")]
    assert dropped[-1] == 'DROP ROLE IF EXISTS "motionile_runtime"'


async def test_the_plan_refuses_a_runtime_url_that_connects_as_the_owner() -> None:
    with pytest.raises(RoleSetupError, match="is the migration owner"):
        await plan_for(FakeConnection(), ["motionile"], "motionile_runtime")


async def test_the_plan_refuses_role_names_that_are_not_plain_identifiers() -> None:
    with pytest.raises(RoleSetupError, match="lowercase Postgres role name"):
        await plan_for(FakeConnection(), ['app"; DROP ROLE x; --'], "motionile_runtime")


async def test_the_plan_reads_the_owner_database_and_schemas_from_the_connection() -> None:
    plan = await plan_for(FakeConnection(), ["motionile_app", "motionile_app"], "motionile_runtime")

    assert plan == PLAN


async def test_applying_without_the_login_role_grants_nothing() -> None:
    connection = FakeConnection()

    problems = await apply(connection, PLAN)

    assert problems == [f"motionile_app: {database_roles.MISSING_LOGIN}"]
    assert connection.executed == []


async def test_applying_to_a_privileged_login_grants_nothing() -> None:
    connection = FakeConnection(roles={"motionile_app": (False, True, False, True, False)})

    problems = await apply(connection, PLAN)

    assert problems == ["motionile_app: has CREATEROLE", "motionile_app: has BYPASSRLS"]
    assert connection.executed == []


async def test_applying_grants_and_then_verifies_the_result() -> None:
    connection = FakeConnection(roles={"motionile_app": PLAIN})

    assert await apply(connection, PLAN) == []
    assert len(connection.executed) == len(grant_statements(PLAN))


async def test_verification_reports_ownership_create_and_missing_dml() -> None:
    connection = FakeConnection(
        roles={"motionile_app": PLAIN},
        findings={
            database_roles.OWNED_SCHEMAS: ["langgraph"],
            database_roles.OWNED_RELATIONS: ["public.users"],
            database_roles.CREATABLE_SCHEMAS: ["public"],
            database_roles.TABLES_WITHOUT_DML: ["public.jobs"],
            database_roles.TABLES_WITH_DDL: ["public.sessions"],
        },
    )

    assert await verify(connection, PLAN) == [
        "motionile_app: owns schema langgraph",
        "motionile_app: owns public.users",
        "motionile_app: may create objects in schema public",
        "motionile_app: lacks DML on public.jobs",
        "motionile_app: holds TRUNCATE, REFERENCES or TRIGGER on public.sessions",
    ]


async def test_revoking_without_the_group_is_a_no_op() -> None:
    connection = FakeConnection()

    assert await revoke(connection, PLAN, drop_group=True) == []
    assert connection.executed == []


async def test_revoking_skips_login_roles_that_are_already_gone() -> None:
    connection = FakeConnection(roles={"motionile_runtime": PLAIN})

    await revoke(connection, PLAN, drop_group=False)

    assert not [statement for statement in connection.executed if "motionile_app" in statement]


def test_the_runtime_logins_come_from_both_runtime_urls_and_never_from_the_owner_url() -> None:
    database = DatabaseSettings(
        url="postgresql://motionile_app:pw@pooler/motionile",
        direct_url="postgresql://motionile_worker:pw@direct/motionile",
        migration_url=SecretStr("postgresql://motionile:owner@direct/motionile"),
    )

    assert runtime_logins(database) == ["motionile_app", "motionile_worker"]


def test_drop_group_is_refused_outside_revoke(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exited:
        database_roles.main(["apply", "--drop-group"])

    assert exited.value.code == database_roles.EXIT_USAGE
    assert "--drop-group only applies to revoke" in capsys.readouterr().err
