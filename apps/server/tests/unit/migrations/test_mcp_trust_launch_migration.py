import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, cast
from uuid import UUID

import pytest
import sqlalchemy as sa
from sqlalchemy.sql.schema import SchemaItem

from motionile.models import metadata
from motionile.modules.access import PERMISSIONS
from motionile.modules.audit import ActorType
from motionile.modules.integrations import INTEGRATION_SCOPES

VERSIONS = Path(__file__).resolve().parents[3] / "migrations" / "versions"
MIGRATION = VERSIONS / "20261104_0010_mcp_trust_launch.py"
PREVIOUS = VERSIONS / "20261102_0009_publishing_foundation.py"
LATER_CHANGES = (VERSIONS / "20261116_0015_mcp_hardening.py", VERSIONS / "20261117_0017_studio.py")
NEW_TABLES = (
    "api_keys",
    "mcp_clients",
    "mcp_grants",
    "mcp_refresh_tokens",
    "integration_usage",
    "content_reports",
    "email_suppressions",
    "contact_messages",
    "user_consents",
)
MUTABLE_TABLES = tuple(table for table in NEW_TABLES if table != "user_consents")
LAUNCH_PERMISSION_KEYS = ("moderation.manage", "support.read", "integrations.manage")
SKILL_VERSION_COLUMNS = {"public_summary_md", "public_summary_reviewed_at", "public_summary_reviewed_by"}
SKILL_VERSION_CONSTRAINTS = {
    "fk_skill_versions_public_summary_reviewed_by_users",
    "ck_skill_versions_public_summary_md_length",
    "ck_skill_versions_public_summary_review_consistent",
}
SHARE_LINK_COLUMNS = {"blocked_at", "blocked_by", "block_reason"}
SHARE_LINK_CONSTRAINTS = {
    "fk_share_links_blocked_by_users",
    "ck_share_links_block_consistent",
    "ck_share_links_block_reason_length",
    "ck_share_links_blocked_by_consistent",
}
EARLIER_ACTOR_TYPES = ("user", "admin", "system", "api_key")
PERFORMANCE_INDEXES = {
    ("jobs", "ix_jobs_user_id_status_created_at_id"),
    ("jobs", "ix_jobs_created_at_id"),
    ("jobs", "ix_jobs_status_created_at_id"),
    ("jobs", "ix_jobs_completed_at"),
    ("jobs", "ix_jobs_in_flight_id"),
    ("jobs", "ix_jobs_awaiting_approval_id"),
    ("publication_targets", "ix_publication_targets_sweep_updated_at_id"),
    ("usage_records", "ix_usage_records_created_at"),
    ("publications", "ix_publications_user_id_created_at_id"),
}
EXPECTED_DELETE_ACTIONS = {
    "fk_api_keys_user_id_users": "CASCADE",
    "fk_mcp_clients_blocked_by_users": "SET NULL",
    "fk_mcp_clients_created_by_users": "SET NULL",
    "fk_mcp_grants_user_id_users": "CASCADE",
    "fk_mcp_grants_client_id_mcp_clients": "CASCADE",
    "fk_mcp_refresh_tokens_grant_id_mcp_grants": "CASCADE",
    "fk_mcp_refresh_tokens_parent_id_mcp_refresh_tokens": "SET NULL",
    "fk_integration_usage_user_id_users": "CASCADE",
    "fk_integration_usage_mcp_grant_id_mcp_grants": "CASCADE",
    "fk_integration_usage_api_key_id_api_keys": "CASCADE",
    "fk_content_reports_share_link_id_share_links": "SET NULL",
    "fk_content_reports_job_id_jobs": "SET NULL",
    "fk_content_reports_voice_id_voices": "SET NULL",
    "fk_content_reports_subject_user_id_users": "CASCADE",
    "fk_content_reports_reporter_id_users": "SET NULL",
    "fk_content_reports_handled_by_users": "SET NULL",
    "fk_email_suppressions_created_by_users": "SET NULL",
    "fk_contact_messages_user_id_users": "SET NULL",
    "fk_contact_messages_handled_by_users": "SET NULL",
    "fk_user_consents_user_id_users": "CASCADE",
}
STATUS_COLUMNS = (
    ("mcp_clients", "registration_type"),
    ("mcp_clients", "token_endpoint_auth_method"),
    ("mcp_grants", "revoke_reason"),
    ("integration_usage", "status"),
    ("content_reports", "status"),
    ("content_reports", "reason"),
    ("email_suppressions", "reason"),
    ("contact_messages", "status"),
    ("user_consents", "document"),
)


def load(path: Path, name: str) -> ModuleType:
    specification = importlib.util.spec_from_file_location(name, path)
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


class RecordingOp:
    def __init__(self) -> None:
        self.metadata = sa.MetaData()
        self.indexes: list[tuple[str, str, list[str], dict[str, Any]]] = []
        self.columns: dict[str, list[sa.Column[Any]]] = {}
        self.checks: list[tuple[str, str, str]] = []
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    @staticmethod
    def f(name: str) -> str:
        return name

    def create_table(self, name: str, *elements: SchemaItem) -> None:
        sa.Table(name, self.metadata, *elements)
        self.calls.append(("create_table", (name,)))

    def create_index(self, name: str, table: str, columns: list[str], **options: Any) -> None:
        self.indexes.append((name, table, columns, options))
        self.calls.append(("create_index", (name, table)))

    def add_column(self, table: str, column: sa.Column[Any]) -> None:
        self.columns.setdefault(table, []).append(column)
        self.calls.append(("add_column", (table, column.name)))

    def create_check_constraint(self, name: str, table: str, condition: str) -> None:
        self.checks.append((name, table, condition))
        self.calls.append(("create_check_constraint", (name, table)))

    def create_foreign_key(self, *arguments: object, **options: object) -> None:
        self.calls.append(("create_foreign_key", (*arguments, options)))

    def drop_constraint(self, name: str, table: str, **options: object) -> None:
        self.calls.append(("drop_constraint", (name, table, options)))

    def drop_index(self, name: str, **options: object) -> None:
        self.calls.append(("drop_index", (name, options)))

    def drop_column(self, table: str, column: str) -> None:
        self.calls.append(("drop_column", (table, column)))

    def drop_table(self, name: str) -> None:
        self.calls.append(("drop_table", (name,)))

    def bulk_insert(self, table: sa.TableClause, rows: list[dict[str, object]]) -> None:
        self.calls.append(("bulk_insert", (table.name, rows)))

    def execute(self, statement: str) -> None:
        self.calls.append(("execute", (statement,)))


@pytest.fixture
def migration() -> ModuleType:
    return load(MIGRATION, "migration_0010")


@pytest.fixture
def upgraded(migration: ModuleType, monkeypatch: pytest.MonkeyPatch) -> RecordingOp:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)
    migration.upgrade()
    return recorder


class SchemaReplay:
    def __init__(self, schema: sa.MetaData) -> None:
        self.schema = schema

    @staticmethod
    def f(name: str) -> str:
        return name

    def add_column(self, table: str, column: sa.Column[Any]) -> None:
        if table in self.schema.tables:
            self.schema.tables[table].append_column(column)

    def create_check_constraint(self, name: str, table: str, condition: str) -> None:
        if table in self.schema.tables:
            self.schema.tables[table].append_constraint(sa.CheckConstraint(condition, name=name))

    def drop_constraint(self, name: str, table: str, *, type_: str) -> None:
        kind = {"check": sa.CheckConstraint}[type_]
        if table not in self.schema.tables:
            return
        target = self.schema.tables[table]
        target.constraints = {item for item in target.constraints if not (isinstance(item, kind) and item.name == name)}

    def create_table(self, name: str, *items: Any) -> None:
        sa.Table(name, self.schema, *items)

    def create_index(self, name: str, table: str, columns: list[str], **options: object) -> None:
        del name, table, columns, options

    def execute(self, statement: str) -> None:
        del statement


@pytest.fixture
def current(upgraded: RecordingOp, monkeypatch: pytest.MonkeyPatch) -> sa.MetaData:
    replay = SchemaReplay(upgraded.metadata)
    for position, path in enumerate(LATER_CHANGES):
        later = load(path, f"later_migration_{position}")
        monkeypatch.setattr(later, "op", replay)
        later.upgrade()
    return replay.schema


@pytest.fixture
def downgraded(migration: ModuleType, monkeypatch: pytest.MonkeyPatch) -> RecordingOp:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)
    migration.downgrade()
    return recorder


def constraint_names(table: sa.Table) -> set[str]:
    return {str(item.name) for item in table.constraints if item.name is not None}


def call_arguments(recorder: RecordingOp, kind: str) -> list[tuple[object, ...]]:
    return [arguments for name, arguments in recorder.calls if name == kind]


def test_the_revision_follows_the_publishing_revision(migration: ModuleType) -> None:
    assert migration.revision == "0010"
    assert migration.down_revision == "0009"
    assert callable(migration.upgrade)
    assert callable(migration.downgrade)


def test_the_new_tables_are_created_in_dependency_order(upgraded: RecordingOp) -> None:
    created = [arguments[0] for arguments in call_arguments(upgraded, "create_table")]

    assert created == list(NEW_TABLES)


@pytest.mark.parametrize("table", NEW_TABLES)
def test_the_migrated_constraints_match_the_models(current: sa.MetaData, table: str) -> None:
    assert constraint_names(current.tables[table]) == constraint_names(metadata.tables[table])


@pytest.mark.parametrize("table", NEW_TABLES)
def test_the_migrated_columns_match_the_models(current: sa.MetaData, table: str) -> None:
    migrated = current.tables[table]
    modeled = metadata.tables[table]

    assert {column.name for column in migrated.columns} == {column.name for column in modeled.columns}
    for column in modeled.columns:
        counterpart = migrated.columns[column.name]
        assert counterpart.nullable == column.nullable, column.name
        assert counterpart.primary_key == column.primary_key, column.name
        assert (counterpart.server_default is None) == (column.server_default is None), column.name
        assert type(counterpart.type) is type(column.type), column.name


def modeled_indexes(tables: tuple[str, ...]) -> dict[tuple[str, str], tuple[tuple[str, ...], bool, bool]]:
    return {
        (table, str(index.name)): (
            tuple(column.name for column in index.columns),
            bool(index.unique),
            index.dialect_options["postgresql"]["where"] is not None,
        )
        for table in tables
        for index in metadata.tables[table].indexes
    }


def test_the_migrated_indexes_match_the_models(upgraded: RecordingOp) -> None:
    migrated = {
        (table, name): (tuple(columns), options.get("unique", False), "postgresql_where" in options)
        for name, table, columns, options in upgraded.indexes
    }
    expected = modeled_indexes(NEW_TABLES)
    expected["skill_versions", "ix_skill_versions_public_summary_reviewed_by"] = (
        ("public_summary_reviewed_by",),
        False,
        False,
    )
    expected["share_links", "ix_share_links_blocked_by"] = (("blocked_by",), False, False)
    modeled_existing = modeled_indexes(("jobs", "publications", "publication_targets", "usage_records"))
    expected |= {key: modeled_existing[key] for key in PERFORMANCE_INDEXES}

    assert migrated == expected


def modeled_index(table: str, name: str) -> sa.Index:
    return next(index for index in metadata.tables[table].indexes if index.name == name)


@pytest.mark.parametrize(("table", "name"), sorted(PERFORMANCE_INDEXES))
def test_each_performance_index_matches_its_model_predicate_and_included_columns(
    upgraded: RecordingOp, table: str, name: str
) -> None:
    migrated = next(item for item in upgraded.indexes if item[0] == name)
    modeled = modeled_index(table, name)
    where = modeled.dialect_options["postgresql"]["where"]
    include = modeled.dialect_options["postgresql"]["include"]

    assert migrated[1] == table
    assert migrated[2] == [column.name for column in modeled.columns]
    assert str(migrated[3].get("postgresql_where", "")) == ("" if where is None else str(where))
    assert list(migrated[3].get("postgresql_include", [])) == list(include or [])


def test_the_existing_publications_index_stays_until_a_later_contract_step(upgraded: RecordingOp) -> None:
    names = {str(index.name) for index in metadata.tables["publications"].indexes}

    assert {"ix_publications_user_id_created_at", "ix_publications_user_id_created_at_id"} <= names
    assert all(item[0] != "ix_publications_user_id_created_at" for item in upgraded.indexes)
    assert not call_arguments(upgraded, "drop_index")


def test_the_downgrade_drops_every_performance_index(migration: ModuleType, downgraded: RecordingOp) -> None:
    dropped = {
        (str(cast("dict[str, object]", arguments[1])["table_name"]), str(arguments[0]))
        for arguments in call_arguments(downgraded, "drop_index")
    }

    assert dropped >= PERFORMANCE_INDEXES
    assert {(table, name) for name, table in migration.PERFORMANCE_INDEXES} == PERFORMANCE_INDEXES
    assert dropped - PERFORMANCE_INDEXES == {
        ("share_links", "ix_share_links_blocked_by"),
        ("skill_versions", "ix_skill_versions_public_summary_reviewed_by"),
    }


def test_one_live_grant_per_user_and_client_is_a_partial_unique_index(upgraded: RecordingOp) -> None:
    index = next(item for item in upgraded.indexes if item[0] == "ix_mcp_grants_user_id_client_id")

    assert index[2] == ["user_id", "client_id"]
    assert index[3]["unique"] is True
    assert str(index[3]["postgresql_where"]) == "revoked_at IS NULL"


@pytest.mark.parametrize("table", NEW_TABLES)
def test_every_foreign_key_chooses_its_delete_action_and_is_indexed(upgraded: RecordingOp, table: str) -> None:
    migrated = upgraded.metadata.tables[table]
    indexed_leading = {columns[0] for _, indexed_table, columns, _ in upgraded.indexes if indexed_table == table}
    indexed_leading |= {
        item.columns.keys()[0] for item in migrated.constraints if isinstance(item, sa.UniqueConstraint)
    }
    indexed_leading |= {column.name for column in migrated.primary_key.columns.values()}
    for item in migrated.constraints:
        if isinstance(item, sa.ForeignKeyConstraint):
            assert item.ondelete in {"CASCADE", "RESTRICT", "SET NULL", "NO ACTION"}, item.name
            assert item.columns.keys()[0] in indexed_leading, item.name


def test_the_delete_actions_follow_the_blueprint(upgraded: RecordingOp) -> None:
    actions = {
        str(item.name): item.ondelete
        for table in NEW_TABLES
        for item in upgraded.metadata.tables[table].constraints
        if isinstance(item, sa.ForeignKeyConstraint)
    }

    assert actions == EXPECTED_DELETE_ACTIONS


@pytest.mark.parametrize("table", MUTABLE_TABLES)
def test_every_mutable_table_has_utc_timestamps(upgraded: RecordingOp, table: str) -> None:
    for name in ("created_at", "updated_at"):
        column = upgraded.metadata.tables[table].columns[name]
        assert isinstance(column.type, sa.DateTime)
        assert column.type.timezone
        assert not column.nullable


def test_the_consent_record_is_append_only_with_a_creation_time_only(upgraded: RecordingOp) -> None:
    consents = upgraded.metadata.tables["user_consents"]
    positions = {(name, str(arguments[0])): position for position, (name, arguments) in enumerate(upgraded.calls)}
    trigger = next(
        statement for name, statement in positions if name == "execute" and "trg_user_consents_append_only" in statement
    )

    assert "updated_at" not in consents.columns
    assert "updated_at" not in metadata.tables["user_consents"].columns
    assert "BEFORE UPDATE OR DELETE ON user_consents" in trigger
    assert "forbid_append_only_mutation()" in trigger
    assert positions["execute", trigger] > positions["create_table", "user_consents"]


@pytest.mark.parametrize(("table", "column"), STATUS_COLUMNS)
def test_statuses_are_text_columns_guarded_by_check_constraints(upgraded: RecordingOp, table: str, column: str) -> None:
    migrated = upgraded.metadata.tables[table]

    assert isinstance(migrated.columns[column].type, sa.Text)
    assert any(
        isinstance(item, sa.CheckConstraint) and column in str(item.sqltext) and " IN (" in str(item.sqltext)
        for item in migrated.constraints
    )


@pytest.mark.parametrize("table", ["api_keys", "mcp_grants"])
def test_the_scope_checks_list_exactly_the_twelve_launch_scopes(
    migration: ModuleType, upgraded: RecordingOp, table: str
) -> None:
    checks = {
        str(item.name): str(item.sqltext)
        for item in upgraded.metadata.tables[table].constraints
        if isinstance(item, sa.CheckConstraint)
    }
    name = f"ck_{table}_scopes_valid"
    launch_scopes = tuple(migration.INTEGRATION_SCOPES)

    assert len(launch_scopes) == 12
    assert INTEGRATION_SCOPES[: len(launch_scopes)] == launch_scopes
    assert all(f"'{scope}'" in checks[name] for scope in launch_scopes)
    assert "studio:" not in checks[name]


@pytest.mark.parametrize("table", NEW_TABLES)
def test_the_migrated_check_conditions_match_the_models(current: sa.MetaData, table: str) -> None:
    def conditions(source: sa.Table) -> dict[str, str]:
        return {
            str(item.name): str(item.sqltext) for item in source.constraints if isinstance(item, sa.CheckConstraint)
        }

    assert conditions(current.tables[table]) == conditions(metadata.tables[table])


def test_the_public_summary_columns_are_added_to_skill_versions_as_modelled(upgraded: RecordingOp) -> None:
    added = {column.name: column for column in upgraded.columns["skill_versions"]}
    modeled = metadata.tables["skill_versions"]
    checks = {name: condition for name, table, condition in upgraded.checks if table == "skill_versions"}
    modeled_checks = {
        str(item.name): str(item.sqltext) for item in modeled.constraints if isinstance(item, sa.CheckConstraint)
    }
    foreign_key = next(
        arguments for arguments in call_arguments(upgraded, "create_foreign_key") if arguments[1] == "skill_versions"
    )

    assert set(added) == SKILL_VERSION_COLUMNS
    for name, column in added.items():
        assert column.nullable
        assert modeled.columns[name].nullable
        assert type(column.type) is type(modeled.columns[name].type), name
    assert checks == {name: modeled_checks[name] for name in checks}
    assert set(checks) | {foreign_key[0]} == SKILL_VERSION_CONSTRAINTS
    assert foreign_key[1:5] == ("skill_versions", "users", ["public_summary_reviewed_by"], ["id"])
    assert foreign_key[5] == {"ondelete": "SET NULL"}
    assert constraint_names(modeled) >= SKILL_VERSION_CONSTRAINTS


def test_the_moderation_block_is_added_to_share_links_as_modelled(upgraded: RecordingOp) -> None:
    added = {column.name: column for column in upgraded.columns["share_links"]}
    modeled = metadata.tables["share_links"]
    checks = {name: condition for name, table, condition in upgraded.checks if table == "share_links"}
    modeled_checks = {
        str(item.name): str(item.sqltext) for item in modeled.constraints if isinstance(item, sa.CheckConstraint)
    }
    foreign_key = next(
        arguments for arguments in call_arguments(upgraded, "create_foreign_key") if arguments[1] == "share_links"
    )

    assert set(added) == SHARE_LINK_COLUMNS
    for name, column in added.items():
        assert column.nullable
        assert modeled.columns[name].nullable
        assert type(column.type) is type(modeled.columns[name].type), name
    assert checks == {name: modeled_checks[name] for name in checks}
    assert checks["ck_share_links_block_consistent"] == "(blocked_at IS NULL) = (block_reason IS NULL)"
    assert set(checks) | {foreign_key[0]} == SHARE_LINK_CONSTRAINTS
    assert foreign_key[1:5] == ("share_links", "users", ["blocked_by"], ["id"])
    assert foreign_key[5] == {"ondelete": "SET NULL"}
    assert constraint_names(modeled) >= SHARE_LINK_CONSTRAINTS


def actor_type_check(recorder: RecordingOp) -> str:
    return next(condition for name, _, condition in recorder.checks if name == "ck_audit_log_actor_type")


def test_the_audit_actor_types_are_widened_with_mcp_clients_only(upgraded: RecordingOp) -> None:
    modeled = next(
        str(item.sqltext)
        for item in metadata.tables["audit_log"].constraints
        if isinstance(item, sa.CheckConstraint) and str(item.name) == "ck_audit_log_actor_type"
    )
    dropped = call_arguments(upgraded, "drop_constraint")
    widened = actor_type_check(upgraded)

    assert dropped == [("ck_audit_log_actor_type", "audit_log", {"type_": "check"})]
    assert widened == modeled
    assert all(f"'{actor}'" in widened for actor in (*EARLIER_ACTOR_TYPES, "mcp_client"))
    assert {member.value for member in ActorType} == {*EARLIER_ACTOR_TYPES, "mcp_client"}


def test_the_downgrade_refuses_to_run_while_mcp_audit_entries_exist(downgraded: RecordingOp) -> None:
    guard = str(downgraded.calls[0][1][0])
    narrowed = actor_type_check(downgraded)

    assert downgraded.calls[0][0] == "execute"
    assert "actor_type = 'mcp_client'" in guard
    assert "RAISE EXCEPTION" in guard
    assert "DELETE" not in guard.upper()
    assert "UPDATE" not in guard.upper()
    assert "'mcp_client'" not in narrowed
    assert all(f"'{actor}'" in narrowed for actor in EARLIER_ACTOR_TYPES)


def test_the_launch_permissions_are_seeded_after_the_schema_and_match_the_catalog(upgraded: RecordingOp) -> None:
    names = [name for name, _ in upgraded.calls]
    inserted = next(arguments for arguments in call_arguments(upgraded, "bulk_insert"))
    rows = cast("list[dict[str, object]]", inserted[1])
    catalog = {definition.key: definition.description for definition in PERMISSIONS}

    assert inserted[0] == "permissions"
    assert [row["key"] for row in rows] == list(LAUNCH_PERMISSION_KEYS)
    assert all(catalog[str(row["key"])] == row["description"] for row in rows)
    assert names.index("bulk_insert") > max(index for index, name in enumerate(names) if name == "create_table")


def test_the_permission_ids_continue_after_the_publishing_permissions(upgraded: RecordingOp) -> None:
    previous = load(PREVIOUS, "migration_0009")
    inserted = next(arguments for arguments in call_arguments(upgraded, "bulk_insert"))
    rows = cast("list[dict[str, object]]", inserted[1])
    first_free = previous.FIRST_PUBLISHING_PERMISSION_INDEX + len(previous.PUBLISHING_PERMISSIONS)

    assert [row["id"] for row in rows] == [
        UUID(f"0199eb00-0000-7000-8000-{index:012d}") for index in range(first_free, first_free + 3)
    ]


def test_every_launch_permission_goes_to_the_admin_role(upgraded: RecordingOp) -> None:
    statements = [str(arguments[0]) for arguments in call_arguments(upgraded, "execute")]
    grant = next(statement for statement in statements if "role_permissions" in statement)

    assert "roles.key = 'admin'" in grant
    assert all(f"'{key}'" in grant for key in LAUNCH_PERMISSION_KEYS)


def test_the_downgrade_undoes_everything_in_reverse_order(downgraded: RecordingOp) -> None:
    kinds = [(name, arguments[0]) for name, arguments in downgraded.calls]
    dropped_columns = [arguments[1] for arguments in call_arguments(downgraded, "drop_column")]
    dropped_constraints = {str(arguments[0]) for arguments in call_arguments(downgraded, "drop_constraint")}
    executed = [str(arguments[0]) for arguments in call_arguments(downgraded, "execute")]

    assert kinds[1][0] == "execute"
    assert all(f"'{key}'" in str(kinds[1][1]) for key in LAUNCH_PERMISSION_KEYS)
    assert set(dropped_columns) == SKILL_VERSION_COLUMNS | SHARE_LINK_COLUMNS
    assert dropped_constraints == SKILL_VERSION_CONSTRAINTS | SHARE_LINK_CONSTRAINTS | {"ck_audit_log_actor_type"}
    assert any("DROP TRIGGER IF EXISTS trg_user_consents_append_only" in statement for statement in executed)
    assert [argument for name, argument in kinds if name == "drop_table"] == list(reversed(NEW_TABLES))
