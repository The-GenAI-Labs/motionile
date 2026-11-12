import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
import sqlalchemy as sa
from sqlalchemy.sql.schema import SchemaItem

from motionile.models import metadata

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "versions" / "20261102_0009_publishing_foundation.py"
PUBLISHING_TABLES = (
    "platform_specs",
    "connected_accounts",
    "account_credentials",
    "publications",
    "publication_targets",
)
INDEXES_ADDED_LATER = {"ix_publications_user_id_created_at_id", "ix_publication_targets_sweep_updated_at_id"}
COLUMNS_ADDED_LATER = {"ai_disclosure_required", "ai_disclosure_applied", "ai_disclosure_method"}
CONSTRAINTS_ADDED_LATER = {
    "ck_publication_targets_ai_disclosure_method",
    "ck_publication_targets_ai_disclosure_required_applied",
    "ck_publication_targets_ai_disclosure_method_consistent",
}


def load_migration() -> ModuleType:
    specification = importlib.util.spec_from_file_location("migration_0009", MIGRATION)
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


class RecordingOp:
    def __init__(self) -> None:
        self.metadata = sa.MetaData()
        self.indexes: list[tuple[str, str, list[str], dict[str, Any]]] = []
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    @staticmethod
    def f(name: str) -> str:
        return name

    def create_table(self, name: str, *elements: SchemaItem) -> None:
        sa.Table(name, self.metadata, *elements)
        self.calls.append(("create_table", (name,)))

    def create_index(self, name: str, table: str, columns: list[str], **options: Any) -> None:
        self.indexes.append((name, table, columns, options))

    def create_foreign_key(self, *arguments: object, **options: object) -> None:
        self.calls.append(("create_foreign_key", (*arguments, options)))

    def drop_constraint(self, *arguments: object, **options: object) -> None:
        self.calls.append(("drop_constraint", (*arguments, options)))

    def drop_table(self, name: str) -> None:
        self.calls.append(("drop_table", (name,)))

    def bulk_insert(self, table: sa.TableClause, rows: list[dict[str, object]]) -> None:
        self.calls.append(("bulk_insert", (table.name, rows)))

    def execute(self, statement: str) -> None:
        self.calls.append(("execute", (statement,)))


@pytest.fixture
def migration() -> ModuleType:
    return load_migration()


@pytest.fixture
def upgraded(migration: ModuleType, monkeypatch: pytest.MonkeyPatch) -> RecordingOp:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)
    migration.upgrade()
    return recorder


def constraint_names(table: sa.Table) -> set[str]:
    return {str(item.name) for item in table.constraints if item.name is not None}


def test_the_revision_follows_the_memory_revision(migration: ModuleType) -> None:
    assert migration.revision == "0009"
    assert migration.down_revision == "0008"
    assert callable(migration.upgrade)
    assert callable(migration.downgrade)


def test_the_five_publishing_tables_are_created_in_dependency_order(upgraded: RecordingOp) -> None:
    created = [arguments[0] for name, arguments in upgraded.calls if name == "create_table"]

    assert created == list(PUBLISHING_TABLES)


@pytest.mark.parametrize("table", PUBLISHING_TABLES)
def test_the_migrated_constraints_match_the_models(upgraded: RecordingOp, table: str) -> None:
    assert constraint_names(upgraded.metadata.tables[table]) == constraint_names(metadata.tables[table]) - (
        CONSTRAINTS_ADDED_LATER
    )


@pytest.mark.parametrize("table", PUBLISHING_TABLES)
def test_the_migrated_columns_match_the_models(upgraded: RecordingOp, table: str) -> None:
    migrated = upgraded.metadata.tables[table]
    modeled = metadata.tables[table]

    assert {column.name for column in migrated.columns} == {column.name for column in modeled.columns} - (
        COLUMNS_ADDED_LATER
    )
    for column in modeled.columns:
        if column.name in COLUMNS_ADDED_LATER:
            continue
        counterpart = migrated.columns[column.name]
        assert counterpart.nullable == column.nullable, column.name
        assert counterpart.primary_key == column.primary_key, column.name
        assert (counterpart.server_default is None) == (column.server_default is None), column.name
        assert type(counterpart.type) is type(column.type), column.name


def test_the_migrated_indexes_match_the_models(upgraded: RecordingOp) -> None:
    migrated = {
        (table, name): (tuple(columns), options.get("unique", False), "postgresql_where" in options)
        for name, table, columns, options in upgraded.indexes
    }
    modeled = {
        (table, index.name): (
            tuple(column.name for column in index.columns),
            bool(index.unique),
            index.dialect_options["postgresql"]["where"] is not None,
        )
        for table in PUBLISHING_TABLES
        for index in metadata.tables[table].indexes
        if index.name not in INDEXES_ADDED_LATER
    }

    assert migrated == modeled


@pytest.mark.parametrize("table", PUBLISHING_TABLES)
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
        for table in PUBLISHING_TABLES
        for item in upgraded.metadata.tables[table].constraints
        if isinstance(item, sa.ForeignKeyConstraint)
    }

    assert actions == {
        "fk_connected_accounts_user_id_users": "CASCADE",
        "fk_connected_accounts_platform_platform_specs": "RESTRICT",
        "fk_account_credentials_connected_account_id_connected_accounts": "CASCADE",
        "fk_publications_user_id_users": "CASCADE",
        "fk_publications_job_id_jobs": "CASCADE",
        "fk_publication_targets_publication_id_publications": "CASCADE",
        "fk_publication_targets_connected_account_id_connected_accounts": "NO ACTION",
        "fk_publication_targets_platform_platform_specs": "RESTRICT",
        "fk_publication_targets_rendition_id_renditions": "NO ACTION",
    }


DEFERRED_FOREIGN_KEYS = {
    "fk_publication_targets_connected_account_id_connected_accounts",
    "fk_publication_targets_rendition_id_renditions",
}


def test_the_no_action_foreign_keys_are_checked_at_commit_so_a_user_cascade_can_remove_both_sides(
    upgraded: RecordingOp,
) -> None:
    constraints = {
        str(item.name): item
        for table in PUBLISHING_TABLES
        for item in upgraded.metadata.tables[table].constraints
        if isinstance(item, sa.ForeignKeyConstraint)
    }
    deferred = {name for name, item in constraints.items() if item.deferrable}

    assert deferred == DEFERRED_FOREIGN_KEYS
    assert {constraints[name].initially for name in deferred} == {"DEFERRED"}
    assert {name for name, item in constraints.items() if item.ondelete == "NO ACTION"} == DEFERRED_FOREIGN_KEYS


def test_the_models_declare_the_same_deferred_foreign_keys() -> None:
    modeled = {
        str(item.name): (item.deferrable, item.initially)
        for table in PUBLISHING_TABLES
        for item in metadata.tables[table].constraints
        if isinstance(item, sa.ForeignKeyConstraint) and item.deferrable
    }

    assert modeled == dict.fromkeys(DEFERRED_FOREIGN_KEYS, (True, "DEFERRED"))


@pytest.mark.parametrize("table", PUBLISHING_TABLES)
def test_every_table_has_utc_timestamps(upgraded: RecordingOp, table: str) -> None:
    for name in ("created_at", "updated_at"):
        column = upgraded.metadata.tables[table].columns[name]
        assert isinstance(column.type, sa.DateTime)
        assert column.type.timezone
        assert not column.nullable


def test_statuses_are_text_columns_guarded_by_check_constraints(upgraded: RecordingOp) -> None:
    for table, column in (
        ("connected_accounts", "status"),
        ("publications", "status"),
        ("publication_targets", "status"),
    ):
        assert isinstance(upgraded.metadata.tables[table].columns[column].type, sa.Text)
        assert f"ck_{table}_status" in constraint_names(upgraded.metadata.tables[table])


def test_the_usage_records_link_and_the_permissions_are_added(upgraded: RecordingOp) -> None:
    names = [name for name, _ in upgraded.calls]
    foreign_key = next(arguments for name, arguments in upgraded.calls if name == "create_foreign_key")
    inserted = next(arguments for name, arguments in upgraded.calls if name == "bulk_insert")

    assert foreign_key[:5] == (
        "fk_usage_records_publication_id_publications",
        "usage_records",
        "publications",
        ["publication_id"],
        ["id"],
    )
    assert foreign_key[5] == {"ondelete": "SET NULL"}
    assert inserted[0] == "permissions"
    rows = cast("list[dict[str, object]]", inserted[1])
    assert [row["key"] for row in rows] == ["publishing.read_all", "publishing.specs.manage"]
    assert names.index("create_foreign_key") < names.index("bulk_insert")


def test_only_the_read_permission_goes_to_the_admin_role(upgraded: RecordingOp) -> None:
    statements = [arguments[0] for name, arguments in upgraded.calls if name == "execute"]

    assert len(statements) == 1
    assert "publishing.read_all" in str(statements[0])
    assert "publishing.specs.manage" not in str(statements[0])


def test_the_downgrade_undoes_everything_in_reverse_order(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)

    migration.downgrade()

    kinds = [(name, arguments[0]) for name, arguments in recorder.calls]
    assert kinds[0][0] == "execute"
    assert "publishing.specs.manage" in str(kinds[0][1])
    assert kinds[1] == ("drop_constraint", "fk_usage_records_publication_id_publications")
    assert [argument for name, argument in kinds if name == "drop_table"] == list(reversed(PUBLISHING_TABLES))
