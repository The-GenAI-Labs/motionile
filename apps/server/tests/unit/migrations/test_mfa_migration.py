import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
import sqlalchemy as sa
from sqlalchemy.sql.schema import SchemaItem

from motionile.modules.auth import MfaFactor, MfaRecoveryCode, Session

VERSIONS = Path(__file__).resolve().parents[3] / "migrations" / "versions"
MIGRATION = VERSIONS / "20261114_0013_mfa.py"
MODELS = {"mfa_factors": MfaFactor, "mfa_recovery_codes": MfaRecoveryCode}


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
        self.calls: list[tuple[str, tuple[object, ...]]] = []
        self.added: dict[str, sa.Column[Any]] = {}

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
        self.added[f"{table}.{column.name}"] = column
        self.calls.append(("add_column", (table, column.name)))

    def drop_column(self, table: str, name: str) -> None:
        self.calls.append(("drop_column", (table, name)))

    def drop_table(self, name: str) -> None:
        self.calls.append(("drop_table", (name,)))


@pytest.fixture
def migration() -> ModuleType:
    return load(MIGRATION, "migration_0013")


@pytest.fixture
def upgraded(migration: ModuleType, monkeypatch: pytest.MonkeyPatch) -> RecordingOp:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)
    migration.upgrade()
    return recorder


@pytest.fixture
def downgraded(migration: ModuleType, monkeypatch: pytest.MonkeyPatch) -> RecordingOp:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)
    migration.downgrade()
    return recorder


def model_table(name: str) -> sa.Table:
    return cast("sa.Table", MODELS[name].__table__)


def checks(table: sa.Table) -> dict[str, str]:
    return {str(item.name): str(item.sqltext) for item in table.constraints if isinstance(item, sa.CheckConstraint)}


def test_the_revision_follows_the_runtime_libraries_revision(migration: ModuleType) -> None:
    assert migration.revision == "0013"
    assert migration.down_revision == "0012"


@pytest.mark.parametrize("name", sorted(MODELS))
def test_each_table_matches_its_model(upgraded: RecordingOp, name: str) -> None:
    migrated = upgraded.metadata.tables[name]
    model = model_table(name)

    assert {column.name for column in migrated.columns} == {column.name for column in model.columns}
    for column in model.columns:
        assert migrated.columns[column.name].nullable == column.nullable, column.name
        assert type(migrated.columns[column.name].type) is type(column.type), column.name
    assert checks(migrated) == checks(model)


@pytest.mark.parametrize("name", sorted(MODELS))
def test_each_table_cascades_from_its_user_and_indexes_the_foreign_key(upgraded: RecordingOp, name: str) -> None:
    migrated = upgraded.metadata.tables[name]
    (foreign_key,) = migrated.foreign_key_constraints
    uniques = [
        [column.name for column in item.columns]
        for item in migrated.constraints
        if isinstance(item, sa.UniqueConstraint)
    ]
    indexed = [columns for _, table, columns, _ in upgraded.indexes if table == name]

    assert foreign_key.ondelete == "CASCADE"
    assert [element.target_fullname for element in foreign_key.elements] == ["users.id"]
    assert any(columns[0] == "user_id" for columns in uniques + indexed)


def test_factors_are_unique_per_user_and_kind_and_only_totp(upgraded: RecordingOp) -> None:
    migrated = upgraded.metadata.tables["mfa_factors"]
    uniques = [
        [column.name for column in item.columns]
        for item in migrated.constraints
        if isinstance(item, sa.UniqueConstraint)
    ]

    assert uniques == [["user_id", "kind"]]
    assert checks(migrated)["ck_mfa_factors_kind"] == "kind IN ('totp')"


def test_recovery_codes_store_only_argon2id_hashes(upgraded: RecordingOp) -> None:
    migrated = upgraded.metadata.tables["mfa_recovery_codes"]

    assert "code" not in migrated.columns
    assert checks(migrated)["ck_mfa_recovery_codes_code_hash_argon2id"] == "code_hash LIKE '$argon2id$%'"


def test_the_session_column_is_a_nullable_expand_step(upgraded: RecordingOp) -> None:
    column = upgraded.added["sessions.mfa_verified_at"]
    model = cast("sa.Table", Session.__table__).columns["mfa_verified_at"]

    assert column.nullable
    assert column.server_default is None
    assert isinstance(column.type, sa.DateTime)
    assert column.type.timezone
    assert model.nullable


def test_the_downgrade_reverses_the_upgrade(upgraded: RecordingOp, downgraded: RecordingOp) -> None:
    assert [name for name, _ in upgraded.calls if name in {"create_table", "add_column"}] == [
        "add_column",
        "create_table",
        "create_table",
    ]
    assert downgraded.calls == [
        ("drop_table", ("mfa_recovery_codes",)),
        ("drop_table", ("mfa_factors",)),
        ("drop_column", ("sessions", "mfa_verified_at")),
    ]
