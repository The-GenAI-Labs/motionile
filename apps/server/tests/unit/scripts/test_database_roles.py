from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import LiteralString

import pytest
from psycopg import sql
from pydantic import SecretStr

from motionile.core.config import DatabaseSettings
from motionile.scripts import database_roles
from motionile.scripts.database_roles import (
    APPEND_ONLY_FLOOR,
    APPEND_ONLY_TABLES,
    CURRENT_IDENTITY,
    EXISTING_SCHEMAS,
    LOGIN_ATTRIBUTES,
    OWNER_CAPABILITIES,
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
    append_only=tuple(sorted(APPEND_ONLY_FLOOR)),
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
    owner: tuple[bool, bool, bool, bool] = (False, True, True, False)
    guards: Sequence[tuple[object, ...]] = field(
        default_factory=lambda: [(schema, table, True) for schema, table in sorted(APPEND_ONLY_FLOOR)]
    )

    async def execute(self, query: LiteralString | sql.Composed, params: dict[str, object] | None = None) -> FakeCursor:
        if isinstance(query, sql.Composed):
            self.executed.append(query.as_string(None))
            return FakeCursor([])
        role = str((params or {}).get("role", ""))
        known = role in self.roles
        answers: dict[LiteralString, list[tuple[object, ...]]] = {
            CURRENT_IDENTITY: [("motionile", "motionile")],
            EXISTING_SCHEMAS: [("public",), ("langgraph",)],
            APPEND_ONLY_TABLES: list(self.guards),
            OWNER_CAPABILITIES: [self.owner],
            ROLE_EXISTS: [(1,)] if known else [],
            LOGIN_ATTRIBUTES: [self.roles[role]] if known else [],
        }
        if query in answers:
            return FakeCursor(answers[query])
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
    assert not [
        statement
        for statement in rendered
        if ("TRUNCATE" in statement and not statement.startswith("REVOKE")) or "CREATE ON" in statement
    ]


def test_append_only_tables_keep_only_select_and_insert_after_the_schema_wide_grant() -> None:
    rendered = [statement.as_string(None) for statement in grant_statements(PLAN)]
    revokes = [
        f'REVOKE UPDATE, DELETE, TRUNCATE ON "public"."{table}" FROM "motionile_runtime"'
        for _, table in sorted(APPEND_ONLY_FLOOR)
    ]
    schema_wide = rendered.index(
        'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA "langgraph" TO "motionile_runtime"'
    )

    assert [statement for statement in rendered if statement.startswith("REVOKE")] == revokes
    assert all(rendered.index(revoke) > schema_wide for revoke in revokes)
    assert rendered.index(revokes[-1]) < rendered.index('GRANT "motionile_runtime" TO "motionile_app"')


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


async def test_the_plan_refuses_a_disabled_append_only_guard() -> None:
    connection = FakeConnection()
    connection.guards = [(schema, table, table != "credit_ledger") for schema, table in sorted(APPEND_ONLY_FLOOR)]

    with pytest.raises(RoleSetupError, match=r"guard trigger is disabled on public\.credit_ledger"):
        await plan_for(connection, ["motionile_app"], "motionile_runtime")


async def test_the_plan_refuses_when_a_known_append_only_table_lost_its_guard() -> None:
    connection = FakeConnection()
    connection.guards = [
        (schema, table, True) for schema, table in sorted(APPEND_ONLY_FLOOR) if table != "audit_log"
    ] + [("public", "brand_new_ledger", True)]

    with pytest.raises(RoleSetupError, match=r"guard trigger is missing on public\.audit_log"):
        await plan_for(connection, ["motionile_app"], "motionile_runtime")


async def test_a_new_append_only_table_beyond_the_floor_is_covered_too() -> None:
    connection = FakeConnection()
    connection.guards = [*connection.guards, ("public", "brand_new_ledger", True)]

    plan = await plan_for(connection, ["motionile_app"], "motionile_runtime")

    assert ("public", "brand_new_ledger") in plan.append_only
    assert set(APPEND_ONLY_FLOOR) < set(plan.append_only)


async def test_the_plan_refuses_to_run_without_a_runtime_login() -> None:
    with pytest.raises(RoleSetupError, match="name no runtime login role"):
        await plan_for(FakeConnection(), [], "motionile_runtime")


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


@pytest.mark.parametrize(
    ("owner", "expected"),
    [
        ((False, False, True, False), "does not own database motionile"),
        ((False, True, False, False), "can neither create motionile_runtime"),
    ],
)
async def test_applying_as_an_owner_that_cannot_hand_out_the_group_grants_nothing(
    owner: tuple[bool, bool, bool, bool], expected: str
) -> None:
    connection = FakeConnection(roles={"motionile_app": PLAIN}, owner=owner)

    problems = await apply(connection, PLAN)

    assert len(problems) == 1
    assert expected in problems[0]
    assert connection.executed == []


@pytest.mark.parametrize("owner", [(True, False, False, False), (False, True, False, True), (False, True, True, False)])
async def test_a_superuser_an_older_server_createrole_or_a_group_admin_may_apply(
    owner: tuple[bool, bool, bool, bool],
) -> None:
    connection = FakeConnection(roles={"motionile_app": PLAIN}, owner=owner)

    assert await apply(connection, PLAN) == []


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
            database_roles.DATABASE_CREATE: ["motionile"],
            database_roles.APPEND_ONLY_WITHOUT_INSERT: ["public.audit_log"],
            database_roles.APPEND_ONLY_MUTABLE: ["public.credit_ledger"],
            database_roles.OTHER_MEMBERSHIPS: ["rds_superuser", "pg_write_all_data"],
        },
    )

    assert await verify(connection, PLAN) == [
        "motionile_app: owns schema langgraph",
        "motionile_app: owns public.users",
        "motionile_app: may create objects in schema public",
        "motionile_app: may create schemas in database motionile",
        "motionile_app: lacks DML on public.jobs",
        "motionile_app: lacks SELECT or INSERT on append-only public.audit_log",
        "motionile_app: may update or delete append-only public.credit_ledger",
        "motionile_app: holds TRUNCATE, REFERENCES or TRIGGER on public.sessions",
        "motionile_app: is a member of role rds_superuser",
        "motionile_app: is a member of role pg_write_all_data",
    ]


def test_memberships_are_walked_recursively_and_only_the_group_is_allowed() -> None:
    assert "WITH RECURSIVE" in database_roles.OTHER_MEMBERSHIPS
    assert "r.rolname <> %(group)s" in database_roles.OTHER_MEMBERSHIPS
    assert "'CREATE'" in database_roles.DATABASE_CREATE


async def test_revoking_without_the_group_is_a_no_op() -> None:
    connection = FakeConnection()

    assert await revoke(connection, PLAN, drop_group=True) == []
    assert connection.executed == []


async def test_revoking_skips_login_roles_that_are_already_gone() -> None:
    connection = FakeConnection(roles={"motionile_runtime": PLAIN})

    await revoke(connection, PLAN, drop_group=False)

    assert not [statement for statement in connection.executed if "motionile_app" in statement]


async def test_the_runtime_logins_are_who_both_runtime_urls_connect_as_never_the_owner_url() -> None:
    database = DatabaseSettings(
        url="postgresql://motionile_app:pw@pooler/motionile",
        direct_url="postgresql://motionile_worker:pw@direct/motionile",
        migration_url=SecretStr("postgresql://motionile:owner@direct/motionile"),
    )
    connected: list[str] = []

    async def identify(url: str) -> str:
        connected.append(url)
        return "pooled_app" if "pooler" in url else "direct_app"

    assert await runtime_logins(database, identify) == ["direct_app", "pooled_app"]
    assert sorted(connected) == [
        "postgresql://motionile_app:pw@pooler/motionile",
        "postgresql://motionile_worker:pw@direct/motionile",
    ]


async def test_a_runtime_url_that_connects_as_the_owner_is_caught_whatever_its_user_name_says() -> None:
    database = DatabaseSettings(url="postgresql://motionile_app:pw@pooler/motionile")

    async def identify(url: str) -> str:
        del url
        return "motionile"

    logins = await runtime_logins(database, identify)

    with pytest.raises(RoleSetupError, match="is the migration owner"):
        await plan_for(FakeConnection(), logins, "motionile_runtime")


def test_drop_group_is_refused_outside_revoke(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exited:
        database_roles.main(["apply", "--drop-group"])

    assert exited.value.code == database_roles.EXIT_USAGE
    assert "--drop-group only applies to revoke" in capsys.readouterr().err
