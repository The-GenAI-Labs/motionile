import argparse
import asyncio
import re
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, replace
from typing import Final, LiteralString, Protocol, TextIO

from psycopg import AsyncConnection, sql

from motionile.core.config import DatabaseSettings, get_settings

RUNTIME_GROUP: Final = "motionile_runtime"
APPLICATION_SCHEMAS: Final = ("public", "langgraph")
TABLE_PRIVILEGES: Final = "SELECT, INSERT, UPDATE, DELETE"
APPEND_ONLY_REVOKED: Final = "UPDATE, DELETE, TRUNCATE"
SEQUENCE_PRIVILEGES: Final = "USAGE, SELECT"
ROLE_NAME_PATTERN: Final = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")
EXIT_FAILED: Final = 1
EXIT_USAGE: Final = 2

LOGIN_ATTRIBUTES: Final[LiteralString] = """
SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication
FROM pg_roles WHERE rolname = %(role)s
"""
ROLE_EXISTS: Final[LiteralString] = "SELECT 1 FROM pg_roles WHERE rolname = %(role)s"
OWNER_CAPABILITIES: Final[LiteralString] = """
SELECT
  owner.rolsuper,
  pg_has_role(current_user, db.datdba, 'MEMBER'),
  coalesce(
    (SELECT pg_has_role(current_user, grp.oid, 'MEMBER WITH ADMIN OPTION') FROM pg_roles grp
     WHERE grp.rolname = %(group)s),
    owner.rolcreaterole
  ),
  current_setting('server_version_num')::integer < 160000 AND owner.rolcreaterole
FROM pg_roles owner, pg_database db
WHERE owner.rolname = current_user AND db.datname = current_database()
"""
APPEND_ONLY_TABLES: Final[LiteralString] = """
SELECT n.nspname, c.relname, bool_and(t.tgenabled <> 'D') FROM pg_trigger t
JOIN pg_class c ON c.oid = t.tgrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_proc p ON p.oid = t.tgfoid
WHERE p.proname = 'forbid_append_only_mutation' AND NOT t.tgisinternal AND n.nspname = ANY(%(schemas)s)
GROUP BY 1, 2
ORDER BY 1, 2
"""
APPEND_ONLY_FLOOR: Final = frozenset(
    {
        ("public", "audit_log"),
        ("public", "credit_ledger"),
        ("public", "usage_records"),
        ("public", "job_events"),
        ("public", "user_consents"),
        ("public", "moderation_events"),
        ("public", "studio_revisions"),
    }
)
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
  AND schemaname || '.' || tablename <> ALL(%(append_only)s)
  AND NOT (
    has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'SELECT')
    AND has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'INSERT')
    AND has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'UPDATE')
    AND has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'DELETE')
  )
ORDER BY 1 LIMIT 20
"""
APPEND_ONLY_WITHOUT_INSERT: Final[LiteralString] = """
SELECT schemaname || '.' || tablename FROM pg_tables
WHERE schemaname || '.' || tablename = ANY(%(append_only)s)
  AND NOT (
    has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'SELECT')
    AND has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'INSERT')
  )
ORDER BY 1
"""
APPEND_ONLY_MUTABLE: Final[LiteralString] = """
SELECT schemaname || '.' || tablename FROM pg_tables
WHERE schemaname || '.' || tablename = ANY(%(append_only)s)
  AND (
    has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'UPDATE')
    OR has_table_privilege(%(role)s, format('%%I.%%I', schemaname, tablename), 'DELETE')
  )
ORDER BY 1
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
OTHER_MEMBERSHIPS: Final[LiteralString] = """
WITH RECURSIVE granted(roleid) AS (
  SELECT m.roleid FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member WHERE r.rolname = %(role)s
  UNION
  SELECT m.roleid FROM pg_auth_members m JOIN granted g ON m.member = g.roleid
)
SELECT r.rolname FROM granted g JOIN pg_roles r ON r.oid = g.roleid
WHERE r.rolname <> %(group)s
ORDER BY 1
"""
DATABASE_CREATE: Final[LiteralString] = """
SELECT current_database() FROM pg_database
WHERE datname = current_database() AND has_database_privilege(%(role)s, datname, 'CREATE')
"""
EXISTING_SCHEMAS: Final[LiteralString] = "SELECT nspname FROM pg_namespace WHERE nspname = ANY(%(schemas)s)"
CURRENT_IDENTITY: Final[LiteralString] = "SELECT current_user, current_database()"
CURRENT_USER: Final[LiteralString] = "SELECT current_user"

ROLE_ATTRIBUTE_LABELS: Final = ("SUPERUSER", "CREATEROLE", "CREATEDB", "BYPASSRLS", "REPLICATION")
MISSING_LOGIN: Final = "the login role does not exist; create it as described in docs/runbooks/database-roles.md"
NO_RUNTIME_LOGIN: Final = "DATABASE_URL and DATABASE_DIRECT_URL name no runtime login role"


class RoleSetupError(Exception):
    pass


class Cursor(Protocol):
    async def fetchone(self) -> tuple[object, ...] | None: ...

    async def fetchall(self) -> list[tuple[object, ...]]: ...


class Connection(Protocol):
    async def execute(self, query: LiteralString | sql.Composed, params: dict[str, object] | None = None) -> Cursor: ...


type Identify = Callable[[str], Awaitable[str]]


@dataclass(frozen=True, slots=True)
class RolePlan:
    owner: str
    database: str
    group: str
    logins: tuple[str, ...]
    schemas: tuple[str, ...]
    append_only: tuple[tuple[str, str], ...] = ()

    @property
    def append_only_names(self) -> list[str]:
        return [f"{schema}.{table}" for schema, table in self.append_only]


def checked_role_name(name: str) -> str:
    if not ROLE_NAME_PATTERN.fullmatch(name):
        message = f"{name!r} is not a lowercase Postgres role name"
        raise RoleSetupError(message)
    return name


def schema_statements(plan: RolePlan, schema_name: str) -> list[sql.Composed]:
    values = {
        "schema": sql.Identifier(schema_name),
        "group": sql.Identifier(plan.group),
        "owner": sql.Identifier(plan.owner),
    }
    return [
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
    ]


def grant_statements(plan: RolePlan) -> list[sql.Composed]:
    group = sql.Identifier(plan.group)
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
        statements.extend(schema_statements(plan, schema_name))
    statements.extend(
        sql.SQL(f"REVOKE {APPEND_ONLY_REVOKED} ON {{table}} FROM {{group}}").format(
            table=sql.Identifier(schema, table), group=group
        )
        for schema, table in plan.append_only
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
    if not checked_logins:
        raise RoleSetupError(NO_RUNTIME_LOGIN)
    if owner in checked_logins:
        message = f"the runtime role {owner!r} is the migration owner; give DATABASE_URL a DML-only login role"
        raise RoleSetupError(message)
    existing = await names(connection, EXISTING_SCHEMAS, {"schemas": list(APPLICATION_SCHEMAS)})
    schemas = tuple(schema for schema in APPLICATION_SCHEMAS if schema in existing)
    cursor = await connection.execute(APPEND_ONLY_TABLES, {"schemas": list(schemas)})
    guards = [(str(schema), str(table), bool(enabled)) for schema, table, enabled in await cursor.fetchall()]
    append_only = tuple((schema, table) for schema, table, _ in guards)
    disabled = sorted(f"{schema}.{table}" for schema, table, enabled in guards if not enabled)
    if disabled:
        message = f"the append-only guard trigger is disabled on {', '.join(disabled)}; enable it before deploying"
        raise RoleSetupError(message)
    if "public" in schemas and not set(append_only) >= APPEND_ONLY_FLOOR:
        missing = sorted(f"{schema}.{table}" for schema, table in APPEND_ONLY_FLOOR - set(append_only))
        message = f"the append-only guard trigger is missing on {', '.join(missing)}"
        raise RoleSetupError(message)
    return RolePlan(
        owner=owner,
        database=database,
        group=checked_role_name(group),
        logins=checked_logins,
        schemas=schemas,
        append_only=append_only,
    )


async def owner_problems(connection: Connection, plan: RolePlan) -> list[str]:
    cursor = await connection.execute(OWNER_CAPABILITIES, {"group": plan.group})
    row = await cursor.fetchone()
    if row is None:
        return [f"could not read the privileges of the migration owner {plan.owner}"]
    superuser, owns_database, administers_group, legacy_createrole = (bool(value) for value in row)
    if superuser:
        return []
    problems: list[str] = []
    if not owns_database:
        problems.append(
            f"the migration owner {plan.owner} does not own database {plan.database}; "
            f"as the master user run ALTER DATABASE {plan.database} OWNER TO {plan.owner}"
        )
    if not (administers_group or legacy_createrole):
        problems.append(
            f"the migration owner {plan.owner} can neither create {plan.group} (CREATEROLE) nor grant it "
            f"(ADMIN OPTION); as the master user run ALTER ROLE {plan.owner} CREATEROLE or "
            f"GRANT {plan.group} TO {plan.owner} WITH ADMIN OPTION"
        )
    return problems


async def login_problems(connection: Connection, login: str) -> list[str] | None:
    cursor = await connection.execute(LOGIN_ATTRIBUTES, {"role": login})
    row = await cursor.fetchone()
    if row is None:
        return None
    return [f"{login}: has {label}" for label, held in zip(ROLE_ATTRIBUTE_LABELS, row, strict=True) if held]


async def privilege_problems(connection: Connection, login: str, plan: RolePlan) -> list[str]:
    params: dict[str, object] = {
        "role": login,
        "group": plan.group,
        "schemas": list(plan.schemas),
        "append_only": plan.append_only_names,
    }
    checks: tuple[tuple[LiteralString, str], ...] = (
        (OWNED_SCHEMAS, "owns schema"),
        (OWNED_RELATIONS, "owns"),
        (CREATABLE_SCHEMAS, "may create objects in schema"),
        (DATABASE_CREATE, "may create schemas in database"),
        (TABLES_WITHOUT_DML, "lacks DML on"),
        (APPEND_ONLY_WITHOUT_INSERT, "lacks SELECT or INSERT on append-only"),
        (APPEND_ONLY_MUTABLE, "may update or delete append-only"),
        (TABLES_WITH_DDL, "holds TRUNCATE, REFERENCES or TRIGGER on"),
        (OTHER_MEMBERSHIPS, "is a member of role"),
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
        problems.extend(await privilege_problems(connection, login, plan))
    return problems


async def apply(connection: Connection, plan: RolePlan) -> list[str]:
    problems = await owner_problems(connection, plan)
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


async def connected_user(url: str) -> str:
    async with await AsyncConnection.connect(url, autocommit=True) as connection:
        cursor = await connection.execute(CURRENT_USER)
        row = await cursor.fetchone()
    if row is None:
        raise RoleSetupError("a runtime URL connected without a current user")
    return str(row[0])


def runtime_urls(database: DatabaseSettings) -> list[str]:
    return sorted({database.with_root_certificate(url) for url in (database.url, database.unpooled_url) if url})


async def runtime_logins(database: DatabaseSettings, identify: Identify = connected_user) -> list[str]:
    logins = sorted({await identify(url) for url in runtime_urls(database)})
    if not logins:
        raise RoleSetupError(NO_RUNTIME_LOGIN)
    return logins


async def run(  # noqa: PLR0913
    command: str,
    *,
    group: str,
    drop_group: bool,
    out: TextIO,
    database: DatabaseSettings | None = None,
    identify: Identify = connected_user,
) -> int:
    settings = database or get_settings().database
    logins = await runtime_logins(settings, identify)
    async with await AsyncConnection.connect(settings.libpq_owner_url) as connection:
        plan = await plan_for(connection, logins, group)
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
        f"in {', '.join(plan.schemas)} (owner {plan.owner}, {len(plan.append_only)} append-only tables)",
        file=out,
    )
    return 0


def parser() -> argparse.ArgumentParser:
    arguments = argparse.ArgumentParser(
        description=(
            "Grant, check or revoke the DML-only privileges of the runtime login roles that DATABASE_URL and "
            "DATABASE_DIRECT_URL connect as, connecting as the migration owner from DATABASE_MIGRATION_URL."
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
