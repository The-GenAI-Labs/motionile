from collections.abc import AsyncIterator
from typing import Final
from urllib.parse import urlsplit, urlunsplit

import pytest
from psycopg import AsyncConnection, errors, sql

from motionile.scripts.database_roles import RolePlan, apply, plan_for, revoke, verify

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
