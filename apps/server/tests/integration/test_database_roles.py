from collections.abc import AsyncIterator
from typing import Final
from urllib.parse import urlsplit, urlunsplit

import pytest
from psycopg import AsyncConnection, errors, sql

from motionile.scripts.database_roles import RolePlan, apply, connected_user, plan_for, revoke, verify

LOGIN: Final = "motionile_app_itest"
GROUP: Final = "motionile_runtime_itest"
PASSWORD: Final = "itest-runtime-password-0123456789"  # noqa: S105
PROBE_TABLE: Final = "phase19_role_probe"


def as_login(url: str) -> str:
    parts = urlsplit(url)
    host = parts.netloc.rsplit("@", 1)[-1]
    return urlunsplit(parts._replace(netloc=f"{LOGIN}:{PASSWORD}@{host}"))


async def owner_connection(url: str) -> AsyncConnection:
    return await AsyncConnection.connect(url, autocommit=True)


@pytest.fixture
async def login_role(migrated_database_url: str) -> AsyncIterator[str]:
    async with await owner_connection(migrated_database_url) as connection:
        await connection.execute(
            sql.SQL("CREATE ROLE {login} LOGIN PASSWORD {password}").format(
                login=sql.Identifier(LOGIN), password=sql.Literal(PASSWORD)
            )
        )
    try:
        yield as_login(migrated_database_url)
    finally:
        async with await owner_connection(migrated_database_url) as connection:
            plan = await plan_for(connection, [LOGIN], GROUP)
            await revoke(connection, plan, drop_group=True)
            await connection.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(PROBE_TABLE)))
            await connection.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(LOGIN)))


async def applied_plan(owner_url: str) -> RolePlan:
    async with await owner_connection(owner_url) as connection:
        plan = await plan_for(connection, [LOGIN], GROUP)
        assert await apply(connection, plan) == []
        assert await apply(connection, plan) == []
    return plan


async def test_the_runtime_role_reads_and_writes_rows_but_cannot_change_the_schema(
    migrated_database_url: str, login_role: str
) -> None:
    plan = await applied_plan(migrated_database_url)
    assert plan.schemas == ("public", "langgraph")

    async with await AsyncConnection.connect(login_role) as runtime:
        await runtime.execute("SELECT count(*) FROM users")
        await runtime.execute("SELECT count(*) FROM langgraph.checkpoints")
        await runtime.execute("SELECT count(*) FROM procrastinate_jobs")
        await runtime.rollback()
        with pytest.raises(errors.InsufficientPrivilege):
            await runtime.execute("CREATE TABLE runtime_cannot_create (id int)")
        await runtime.rollback()
        with pytest.raises(errors.InsufficientPrivilege):
            await runtime.execute("TRUNCATE users")
        await runtime.rollback()
        with pytest.raises(errors.InsufficientPrivilege):
            await runtime.execute("ALTER TABLE users ADD COLUMN runtime_cannot_alter int")
        await runtime.rollback()


async def test_a_table_the_owner_creates_later_is_granted_through_default_privileges(
    migrated_database_url: str, login_role: str
) -> None:
    await applied_plan(migrated_database_url)
    async with await owner_connection(migrated_database_url) as owner:
        await owner.execute(
            sql.SQL("CREATE TABLE {} (id bigserial PRIMARY KEY, note text)").format(sql.Identifier(PROBE_TABLE))
        )

    async with await AsyncConnection.connect(login_role, autocommit=True) as runtime:
        await runtime.execute(sql.SQL("INSERT INTO {} (note) VALUES ('ok')").format(sql.Identifier(PROBE_TABLE)))
        await runtime.execute(sql.SQL("DELETE FROM {}").format(sql.Identifier(PROBE_TABLE)))

    async with await owner_connection(migrated_database_url) as owner:
        assert await verify(owner, await plan_for(owner, [LOGIN], GROUP)) == []


async def test_revoking_takes_every_privilege_back(migrated_database_url: str, login_role: str) -> None:
    await applied_plan(migrated_database_url)
    async with await owner_connection(migrated_database_url) as owner:
        plan = await plan_for(owner, [LOGIN], GROUP)
        assert await revoke(owner, plan, drop_group=False) == []
        assert await revoke(owner, plan, drop_group=False) == []
        problems = await verify(owner, plan)

    assert any(problem.startswith(f"{LOGIN}: lacks DML on public.") for problem in problems)
    async with await AsyncConnection.connect(login_role) as runtime:
        with pytest.raises(errors.InsufficientPrivilege):
            await runtime.execute("SELECT count(*) FROM users")


async def test_the_runtime_role_appends_but_never_rewrites_append_only_rows_even_with_the_purge_flag(
    migrated_database_url: str, login_role: str
) -> None:
    plan = await applied_plan(migrated_database_url)
    assert ("public", "audit_log") in plan.append_only
    assert ("public", "credit_ledger") in plan.append_only

    async with await AsyncConnection.connect(login_role) as runtime:
        await runtime.execute("SET LOCAL motionile.allow_purge = 'on'")
        for statement in (
            "DELETE FROM audit_log",
            "UPDATE credit_ledger SET delta = delta",
            "DELETE FROM job_events",
            "DELETE FROM user_consents",
            "DELETE FROM moderation_events",
            "TRUNCATE usage_records",
        ):
            with pytest.raises(errors.InsufficientPrivilege):
                await runtime.execute(statement)
            await runtime.rollback()
        cursor = await runtime.execute("SELECT motionile_purge_job_events(now() + interval '100 years', 10)")
        assert await cursor.fetchone() == (0,)
        await runtime.rollback()


@pytest.mark.usefixtures("login_role")
async def test_a_runtime_login_that_holds_another_role_or_may_create_schemas_is_reported(
    migrated_database_url: str,
) -> None:
    plan = await applied_plan(migrated_database_url)
    async with await owner_connection(migrated_database_url) as owner:
        await owner.execute(sql.SQL("GRANT pg_read_all_data TO {}").format(sql.Identifier(LOGIN)))
        database = (await (await owner.execute("SELECT current_database()")).fetchone() or ("",))[0]
        await owner.execute(
            sql.SQL("GRANT CREATE ON DATABASE {} TO {}").format(sql.Identifier(str(database)), sql.Identifier(LOGIN))
        )
        try:
            problems = await verify(owner, plan)
        finally:
            await owner.execute(sql.SQL("REVOKE pg_read_all_data FROM {}").format(sql.Identifier(LOGIN)))
            await owner.execute(
                sql.SQL("REVOKE CREATE ON DATABASE {} FROM {}").format(
                    sql.Identifier(str(database)), sql.Identifier(LOGIN)
                )
            )

    assert f"{LOGIN}: is a member of role pg_read_all_data" in problems
    assert f"{LOGIN}: may create schemas in database {database}" in problems


async def test_the_runtime_login_is_read_from_the_connection_itself(login_role: str) -> None:
    assert await connected_user(login_role) == LOGIN
