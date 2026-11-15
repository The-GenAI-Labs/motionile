import argparse
import asyncio
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Final, LiteralString, Protocol, TextIO

from psycopg import AsyncConnection, sql

from motionile.core.config import DatabaseSettings, get_settings

RUNTIME_GROUP: Final = "motionile_runtime"
APPLICATION_SCHEMAS: Final = ("public", "langgraph")
TABLE_PRIVILEGES: Final = "SELECT, INSERT, UPDATE, DELETE"
SEQUENCE_PRIVILEGES: Final = "USAGE, SELECT"
ROLE_NAME_PATTERN: Final = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
EXIT_FAILED: Final = 1
EXIT_USAGE: Final = 2

LOGIN_ATTRIBUTES: Final[LiteralString] = """
SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication
FROM pg_roles WHERE rolname = %(role)s
"""
ROLE_EXISTS: Final[LiteralString] = "SELECT 1 FROM pg_roles WHERE rolname = %(role)s"
OWNED_SCHEMAS: Final[LiteralString] = """
SELECT nspname FROM pg_namespace
WHERE nspname = ANY(%(schemas)s) AND pg_has_role(%(role)s, nspowner, 'USAGE')
ORDER BY nspname
"""
OWNED_RELATIONS: Final[LiteralString] = """
SELECT n.nspname || '.' || c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = ANY(%(schemas)s) AND pg_has_role(%(role)s, c.relowner, 'USAGE')
ORDER BY 1 LIMIT 20
"""
CREATABLE_SCHEMAS: Final[LiteralString] = """
SELECT nspname FROM pg_namespace
WHERE nspname = ANY(%(schemas)s) AND has_schema_privilege(%(role)s, nspname, 'CREATE')
ORDER BY nspname
"""
TABLES_WITHOUT_DML: Final[LiteralString] = """
SELECT schemaname || '.' || tablename FROM pg_tables
WHERE schemaname = ANY(%(schemas)s)
  AND NOT (
    has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'SELECT')
    AND has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'INSERT')
    AND has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'UPDATE')
    AND has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'DELETE')
  )
ORDER BY 1 LIMIT 20
"""
TABLES_WITH_DDL: Final[LiteralString] = """
SELECT schemaname || '.' || tablename FROM pg_tables
WHERE schemaname = ANY(%(schemas)s)
  AND (
    has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'TRUNCATE')
    OR has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'REFERENCES')
    OR has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'TRIGGER')
  )
ORDER BY 1 LIMIT 20
"""
EXISTING_SCHEMAS: Final[LiteralString] = "SELECT nspname FROM pg_namespace WHERE nspname = ANY(%(schemas)s)"
CURRENT_IDENTITY: Final[LiteralString] = "SELECT current_user, current_database()"


class RoleSetupError(Exception):
    pass


class Cursor(Protocol):
    async def fetchone(self) -> tuple[object, ...] | None: ...

    async def fetchall(self) -> list[tuple[object, ...]]: ...


class Connection(Protocol):
    async def execute(self, query: LiteralString | sql.Composed, params: dict[str, object] | None = None) -> Cursor: ...


@dataclass(frozen=True, slots=True)
class RolePlan:
    owner: str
    database: str
    group: str
    logins: tuple[str, ...]
    schemas: tuple[str, ...]


def checked_role_name(name: str) -> str:
    if not ROLE_NAME_PATTERN.fullmatch(name):
        message = f"{name!r} is not a lowercase Postgres role name"
        raise RoleSetupError(message)
    return name


def grant_statements(plan: RolePlan) -> list[sql.Composed]:
    group = sql.Identifier(plan.group)
    owner = sql.Identifier(plan.owner)
    statements = [
        sql.SQL(
            "DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = {name}) "
            "THEN CREATE ROLE {group} NOLOGIN; END IF; END $$"
        ).format(name=sql.Literal(plan.group), group=group),
        sql.SQL("GRANT CONNECT ON DATABASE {database} TO {group}").format(
            database=sql.Identifier(plan.database), group=group
        ),
    ]
    for schema_name in plan.schemas:
        schema = sql.Identifier(schema_name)
        values = {"schema": schema, "group": group, "owner": owner}
        statements.extend(
            sql.SQL(template).format(**values)
            for template in (
                "GRANT USAGE ON SCHEMA {schema} TO {group}",
                f"GRANT {TABLE_PRIVILEGES} ON ALL TABLES IN SCHEMA {{schema}} TO {{group}}",
                f"GRANT {SEQUENCE_PRIVILEGES} ON ALL SEQUENCES IN SCHEMA {{schema}} TO {{group}}",
                "GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA {schema} TO {group}",
                "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema} "
                f"GRANT {TABLE_PRIVILEGES} ON TABLES TO {{group}}",
                "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema} "
                f"GRANT {SEQUENCE_PRIVILEGES} ON SEQUENCES TO {{group}}",
                "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema} GRANT EXECUTE ON FUNCTIONS TO {group}",
            )
        )
    statements.extend(
        sql.SQL("GRANT {group} TO {login}").format(group=group, login=sql.Identifier(login)) for login in plan.logins
    )
    return statements


def revoke_statements(plan: RolePlan, *, drop_group: bool) -> list[sql.Composed]:
    group = sql.Identifier(plan.group)
    owner = sql.Identifier(plan.owner)
    statements = [
        sql.SQL("REVOKE {group} FROM {login}").format(group=group, login=sql.Identifier(login)) for login in plan.logins
    ]
    for schema_name in plan.schemas:
        schema = sql.Identifier(schema_name)
        values = {"schema": schema, "group": group, "owner": owner}
        statements.extend(
            sql.SQL(template).format(**values)
            for template in (
                "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema} REVOKE ALL ON TABLES FROM {group}",
                "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema} REVOKE ALL ON SEQUENCES FROM {group}",
                "ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema} REVOKE ALL ON FUNCTIONS FROM {group}",
                "REVOKE ALL ON ALL TABLES IN SCHEMA {schema} FROM {group}",
                "REVOKE ALL ON ALL SEQUENCES IN SCHEMA {schema} FROM {group}",
                "REVOKE ALL ON ALL FUNCTIONS IN SCHEMA {schema} FROM {group}",
                "REVOKE ALL ON SCHEMA {schema} FROM {group}",
            )
        )
    statements.append(
        sql.SQL("REVOKE ALL ON DATABASE {database} FROM {group}").format(
            database=sql.Identifier(plan.database), group=group
        )
    )
    if drop_group:
        statements.append(sql.SQL("DROP ROLE IF EXISTS {group}").format(group=group))
    return statements


async def names(connection: Connection, query: LiteralString, params: dict[str, object]) -> list[str]:
    cursor = await connection.execute(query, params)
    return [str(row[0]) for row in await cursor.fetchall()]


async def role_exists(connection: Connection, role: str) -> bool:
    cursor = await connection.execute(ROLE_EXISTS, {"role": role})
    return await cursor.fetchone() is not None


async def plan_for(connection: Connection, logins: Sequence[str], group: str) -> RolePlan:
    cursor = await connection.execute(CURRENT_IDENTITY)
    row = await cursor.fetchone()
    if row is None:
        raise RoleSetupError("could not read the current user and database")
    owner, database = str(row[0]), str(row[1])
    checked_logins = tuple(sorted({checked_role_name(login) for login in logins}))
    if owner in checked_logins:
        message = f"the runtime role {owner!r} is the migration owner; give DATABASE_URL a DML-only login role"
        raise RoleSetupError(message)
    schemas = await names(connection, EXISTING_SCHEMAS, {"schemas": list(APPLICATION_SCHEMAS)})
    return RolePlan(
        owner=owner,
        database=database,
        group=checked_role_name(group),
        logins=checked_logins,
        schemas=tuple(schema for schema in APPLICATION_SCHEMAS if schema in schemas),
    )


ROLE_ATTRIBUTE_LABELS: Final = ("SUPERUSER", "CREATEROLE", "CREATEDB", "BYPASSRLS", "REPLICATION")
MISSING_LOGIN: Final = "the login role does not exist; create it as described in docs/runbooks/database-roles.md"


async def login_problems(connection: Connection, login: str) -> list[str] | None:
    cursor = await connection.execute(LOGIN_ATTRIBUTES, {"role": login})
    row = await cursor.fetchone()
    if row is None:
        return None
    return [f"{login}: has {label}" for label, held in zip(ROLE_ATTRIBUTE_LABELS, row, strict=True) if held]


async def privilege_problems(connection: Connection, login: str, schemas: Sequence[str]) -> list[str]:
    params: dict[str, object] = {"role": login, "schemas": list(schemas)}
    checks: tuple[tuple[LiteralString, str], ...] = (
        (OWNED_SCHEMAS, "owns schema"),
        (OWNED_RELATIONS, "owns"),
        (CREATABLE_SCHEMAS, "may create objects in schema"),
        (TABLES_WITHOUT_DML, "lacks DML on"),
        (TABLES_WITH_DDL, "holds TRUNCATE, REFERENCES or TRIGGER on"),
    )
    problems: list[str] = []
    for query, label in checks:
        problems.extend(f"{login}: {label} {name}" for name in await names(connection, query, params))
    return problems


async def verify(connection: Connection, plan: RolePlan) -> list[str]:
    problems: list[str] = []
    for login in plan.logins:
        attributes = await login_problems(connection, login)
        if attributes is None:
            problems.append(f"{login}: {MISSING_LOGIN}")
            continue
        problems.extend(attributes)
        problems.extend(await privilege_problems(connection, login, plan.schemas))
    return problems


async def apply(connection: Connection, plan: RolePlan) -> list[str]:
    problems: list[str] = []
    for login in plan.logins:
        attributes = await login_problems(connection, login)
        problems.extend([f"{login}: {MISSING_LOGIN}"] if attributes is None else attributes)
    if problems:
        return problems
    for statement in grant_statements(plan):
        await connection.execute(statement)
    return await verify(connection, plan)


async def revoke(connection: Connection, plan: RolePlan, *, drop_group: bool) -> list[str]:
    if not await role_exists(connection, plan.group):
        return []
    existing = tuple([login for login in plan.logins if await role_exists(connection, login)])
    for statement in revoke_statements(replace(plan, logins=existing), drop_group=drop_group):
        await connection.execute(statement)
    return []


def runtime_logins(database: DatabaseSettings) -> list[str]:
    return sorted(name for name in database.runtime_user_names if name)


async def run(command: str, *, group: str, drop_group: bool, out: TextIO) -> int:
    database = get_settings().database
    async with await AsyncConnection.connect(database.libpq_owner_url) as connection:
        plan = await plan_for(connection, runtime_logins(database), group)
        if command == "apply":
            problems = await apply(connection, plan)
        elif command == "revoke":
            problems = await revoke(connection, plan, drop_group=drop_group)
        else:
            problems = await verify(connection, plan)
        if problems:
            await connection.rollback()
            for problem in problems:
                print(f"database-roles: {problem}", file=out)
            return EXIT_FAILED
        await connection.commit()
    print(
        f"database-roles: {command} done for {', '.join(plan.logins)} through {plan.group} "
        f"in {', '.join(plan.schemas)} (owner {plan.owner})",
        file=out,
    )
    return 0


def parser() -> argparse.ArgumentParser:
    arguments = argparse.ArgumentParser(
        description=(
            "Grant, check or revoke the DML-only privileges of the runtime login roles named by DATABASE_URL and "
            "DATABASE_DIRECT_URL, connecting as the migration owner from DATABASE_MIGRATION_URL."
        )
    )
    arguments.add_argument("command", choices=("apply", "check", "revoke"))
    arguments.add_argument("--group", default=RUNTIME_GROUP)
    arguments.add_argument("--drop-group", action="store_true")
    return arguments


def main(argv: list[str] | None = None) -> None:
    options = parser().parse_args(argv)
    if options.drop_group and options.command != "revoke":
        print("database-roles: --drop-group only applies to revoke", file=sys.stderr)
        sys.exit(EXIT_USAGE)
    try:
        code = asyncio.run(run(options.command, group=options.group, drop_group=options.drop_group, out=sys.stdout))
    except RoleSetupError as error:
        print(f"database-roles: {error}", file=sys.stderr)
        code = EXIT_FAILED
    sys.exit(code)


if __name__ == "__main__":
    main()
