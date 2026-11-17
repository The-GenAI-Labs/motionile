import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
import sqlalchemy as sa

from motionile.models import metadata
from motionile.modules.credits import UsageRecord
from motionile.modules.integrations import INTEGRATION_SCOPES, ApiKey, IntegrationUsage, McpClient, McpGrant
from motionile.scripts.database_roles import APPEND_ONLY_FLOOR

VERSIONS = Path(__file__).resolve().parents[3] / "migrations" / "versions"
MIGRATION = VERSIONS / "20261117_0017_studio.py"
STUDIO_TABLES = ("studio_projects", "studio_revisions", "studio_assets", "studio_exports")
SCOPE_MODELS: dict[str, Any] = {
    "api_keys": ApiKey,
    "mcp_grants": McpGrant,
    "mcp_clients": McpClient,
    "integration_usage": IntegrationUsage,
    "usage_records": UsageRecord,
}


def load(path: Path, name: str) -> ModuleType:
    specification = importlib.util.spec_from_file_location(name, path)
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


class RecordingOp:
    def __init__(self) -> None:
        self.schema = sa.MetaData()
        self.indexes: dict[str, tuple[str, tuple[str, ...], dict[str, object]]] = {}
        self.checks: dict[str, tuple[str, str]] = {}
        self.columns: dict[str, list[str]] = {}
        self.calls: list[tuple[str, tuple[object, ...]]] = []

    @staticmethod
    def f(name: str) -> str:
        return name

    def create_table(self, name: str, *items: Any) -> None:
        sa.Table(name, self.schema, *items)
        self.calls.append(("create_table", (name,)))

    def create_index(self, name: str, table: str, columns: list[str], **options: object) -> None:
        self.indexes[name] = (table, tuple(columns), options)

    def create_check_constraint(self, name: str, table: str, condition: str) -> None:
        self.checks[name] = (table, condition)
        self.calls.append(("create_check_constraint", (table, name)))

    def drop_constraint(self, name: str, table: str, *, type_: str) -> None:
        self.calls.append(("drop_constraint", (table, name, type_)))

    def drop_table(self, name: str) -> None:
        self.calls.append(("drop_table", (name,)))

    def add_column(self, table: str, column: sa.Column[Any]) -> None:
        self.columns.setdefault(table, []).append(column.name)
        self.calls.append(("add_column", (table, column.name)))

    def drop_column(self, table: str, column: str) -> None:
        self.calls.append(("drop_column", (table, column)))

    def execute(self, statement: str) -> None:
        self.calls.append(("execute", (statement,)))


@pytest.fixture
def migration() -> ModuleType:
    return load(MIGRATION, "migration_0017")


def run(migration: ModuleType, monkeypatch: pytest.MonkeyPatch, step: str) -> RecordingOp:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)
    getattr(migration, step)()
    return recorder


def checks_of(table: sa.Table) -> dict[str, str]:
    return {str(item.name): str(item.sqltext) for item in table.constraints if isinstance(item, sa.CheckConstraint)}


def foreign_keys_of(table: sa.Table) -> dict[str, tuple[str, str | None]]:
    return {
        str(item.name): (item.elements[0].target_fullname, item.ondelete)
        for item in table.constraints
        if isinstance(item, sa.ForeignKeyConstraint)
    }


def test_the_revision_follows_the_owner_only_purges(migration: ModuleType) -> None:
    assert migration.revision == "0017"
    assert migration.down_revision == "0016"


@pytest.mark.parametrize("table", STUDIO_TABLES)
def test_each_table_matches_its_model(migration: ModuleType, monkeypatch: pytest.MonkeyPatch, table: str) -> None:
    upgraded = run(migration, monkeypatch, "upgrade")
    created = upgraded.schema.tables[table]
    modeled = metadata.tables[table]

    assert set(created.columns.keys()) == set(modeled.columns.keys())
    for name, column in modeled.columns.items():
        assert created.columns[name].nullable == column.nullable, name
    assert checks_of(created) == checks_of(modeled)
    assert foreign_keys_of(created) == foreign_keys_of(modeled)


@pytest.mark.parametrize("table", STUDIO_TABLES)
def test_every_model_index_is_created(migration: ModuleType, monkeypatch: pytest.MonkeyPatch, table: str) -> None:
    upgraded = run(migration, monkeypatch, "upgrade")
    modeled = metadata.tables[table]

    for index in modeled.indexes:
        assert index.name in upgraded.indexes, index.name
        created_table, columns, _ = upgraded.indexes[str(index.name)]
        assert created_table == table
        assert columns == tuple(column.name for column in index.columns)


@pytest.mark.parametrize("table", STUDIO_TABLES)
def test_every_foreign_key_is_indexed(migration: ModuleType, monkeypatch: pytest.MonkeyPatch, table: str) -> None:
    upgraded = run(migration, monkeypatch, "upgrade")
    created = upgraded.schema.tables[table]
    leading = {columns[0] for owner, columns, _ in upgraded.indexes.values() if owner == table}
    unique_leading = {
        item.columns[0].name for item in created.constraints if isinstance(item, sa.UniqueConstraint) and item.columns
    }

    for foreign_key in created.foreign_keys:
        assert foreign_key.parent.name in leading | unique_leading, foreign_key.parent.name


def test_revisions_are_append_only_and_on_the_role_floor(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    upgraded = run(migration, monkeypatch, "upgrade")
    statements = [str(arguments[0]) for name, arguments in upgraded.calls if name == "execute"]

    assert any(
        "trg_studio_revisions_append_only" in statement and "forbid_append_only_mutation()" in statement
        for statement in statements
    )
    assert "updated_at" not in upgraded.schema.tables["studio_revisions"].columns
    assert ("public", "studio_revisions") in APPEND_ONLY_FLOOR


def test_scope_and_reference_checks_match_the_models(migration: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    upgraded = run(migration, monkeypatch, "upgrade")
    modeled: dict[str, str] = {}
    for model in SCOPE_MODELS.values():
        modeled.update(checks_of(cast("sa.Table", model.__table__)))

    assert set(upgraded.checks) == {
        "ck_api_keys_scopes_valid",
        "ck_mcp_grants_scopes_valid",
        "ck_mcp_clients_allowed_scopes_valid",
        "ck_integration_usage_reference_type",
        "ck_usage_records_counters_non_negative",
    }
    for name, (_, condition) in upgraded.checks.items():
        assert condition == modeled[name], name
    assert INTEGRATION_SCOPES[-2:] == ("studio:read", "studio:write")
    assert upgraded.columns == {"usage_records": ["audio_ms"]}
    assert "audio_ms" in cast("sa.Table", UsageRecord.__table__).columns


def test_the_downgrade_refuses_studio_values_then_reverses(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    downgraded = run(migration, monkeypatch, "downgrade")

    first_name, first_arguments = downgraded.calls[0]
    assert first_name == "execute"
    guard = str(first_arguments[0])
    assert "studio:read" in guard
    assert "reference_type = 'studio_export'" in guard
    dropped = [arguments[0] for name, arguments in downgraded.calls if name == "drop_table"]
    assert dropped == ["studio_exports", "studio_assets", "studio_revisions", "studio_projects"]
    _, reference = downgraded.checks["ck_integration_usage_reference_type"]
    assert "studio_export" not in reference
    for name in ("ck_api_keys_scopes_valid", "ck_mcp_grants_scopes_valid", "ck_mcp_clients_allowed_scopes_valid"):
        _, condition = downgraded.checks[name]
        assert "studio:" not in condition
    _, counters = downgraded.checks["ck_usage_records_counters_non_negative"]
    assert "audio_ms" not in counters
    assert ("drop_column", ("usage_records", "audio_ms")) in downgraded.calls
