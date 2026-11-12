import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, cast
from uuid import UUID

import pytest
import sqlalchemy as sa
from sqlalchemy.sql.schema import SchemaItem

from motionile.modules.access import PERMISSIONS
from motionile.modules.runtime_assets import RUNTIME_ASSET_KINDS, RuntimeAsset

VERSIONS = Path(__file__).resolve().parents[3] / "migrations" / "versions"
MIGRATION = VERSIONS / "20261108_0012_runtime_libraries.py"
PREVIOUS = VERSIONS / "20261105_0011_safety_brand_formats_media.py"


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

    @staticmethod
    def f(name: str) -> str:
        return name

    def create_table(self, name: str, *elements: SchemaItem) -> None:
        sa.Table(name, self.metadata, *elements)
        self.calls.append(("create_table", (name,)))

    def create_index(self, name: str, table: str, columns: list[str], **options: Any) -> None:
        self.indexes.append((name, table, columns, options))
        self.calls.append(("create_index", (name, table)))

    def drop_table(self, name: str) -> None:
        self.calls.append(("drop_table", (name,)))

    def bulk_insert(self, table: sa.TableClause, rows: list[dict[str, object]]) -> None:
        self.calls.append(("bulk_insert", (table.name, rows)))

    def execute(self, statement: str) -> None:
        self.calls.append(("execute", (statement,)))


@pytest.fixture
def migration() -> ModuleType:
    return load(MIGRATION, "migration_0012")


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


def table(recorder: RecordingOp) -> sa.Table:
    return recorder.metadata.tables["runtime_assets"]


def checks(recorder: RecordingOp) -> dict[str, str]:
    return {
        str(item.name): str(item.sqltext)
        for item in table(recorder).constraints
        if isinstance(item, sa.CheckConstraint)
    }


def test_the_revision_follows_the_safety_revision(migration: ModuleType) -> None:
    assert migration.revision == "0012"
    assert migration.down_revision == "0011"


def test_the_table_matches_the_model_columns_and_nullability(upgraded: RecordingOp) -> None:
    migrated = table(upgraded)
    model = cast("sa.Table", RuntimeAsset.__table__)

    assert {column.name for column in migrated.columns} == {column.name for column in model.columns}
    for column in model.columns:
        assert migrated.columns[column.name].nullable == column.nullable, column.name
        assert type(migrated.columns[column.name].type) is type(column.type), column.name


def test_the_checks_match_the_model_and_the_kinds(upgraded: RecordingOp) -> None:
    model = cast("sa.Table", RuntimeAsset.__table__)
    model_checks = {
        str(item.name): str(item.sqltext) for item in model.constraints if isinstance(item, sa.CheckConstraint)
    }
    migrated = checks(upgraded)

    assert set(migrated) == set(model_checks)
    assert migrated == model_checks
    assert all(f"'{kind}'" in migrated["ck_runtime_assets_kind"] for kind in RUNTIME_ASSET_KINDS)


def test_the_slug_is_unique_and_the_foreign_key_sets_null(upgraded: RecordingOp) -> None:
    migrated = table(upgraded)
    uniques = [item for item in migrated.constraints if isinstance(item, sa.UniqueConstraint)]
    (foreign_key,) = migrated.foreign_key_constraints

    assert [[column.name for column in item.columns] for item in uniques] == [["slug"]]
    assert foreign_key.ondelete == "SET NULL"
    assert [element.target_fullname for element in foreign_key.elements] == ["users.id"]
    assert ("ix_runtime_assets_created_by", "runtime_assets", ["created_by"], {}) in upgraded.indexes


def test_the_enabled_catalog_index_is_partial(upgraded: RecordingOp) -> None:
    (_, _, columns, options) = next(index for index in upgraded.indexes if index[0] == "ix_runtime_assets_kind_enabled")

    assert columns == ["kind", "slug"]
    assert str(options["postgresql_where"]) == "enabled"


def test_the_permission_continues_the_id_sequence_and_matches_the_catalog(upgraded: RecordingOp) -> None:
    previous = load(PREVIOUS, "migration_0011_for_0012")
    inserted = next(arguments for name, arguments in upgraded.calls if name == "bulk_insert")
    rows = cast("list[dict[str, object]]", inserted[1])
    catalog = {definition.key: definition.description for definition in PERMISSIONS}
    first_free = previous.FIRST_SAFETY_PERMISSION_INDEX + len(previous.SAFETY_PERMISSIONS)

    assert inserted[0] == "permissions"
    assert [row["key"] for row in rows] == ["runtime.assets.manage"]
    assert rows[0]["description"] == catalog["runtime.assets.manage"]
    assert rows[0]["id"] == UUID(f"0199eb00-0000-7000-8000-{first_free:012d}")


def test_admins_are_granted_the_permission_after_the_schema(upgraded: RecordingOp) -> None:
    names = [name for name, _ in upgraded.calls]
    grant = str(next(arguments[0] for name, arguments in upgraded.calls if name == "execute"))

    assert names.index("bulk_insert") > names.index("create_table")
    assert "roles.key = 'admin'" in grant
    assert "'runtime.assets.manage'" in grant
    assert "super_admin" not in grant


def test_the_downgrade_removes_the_permission_then_the_table(downgraded: RecordingOp) -> None:
    assert downgraded.calls == [
        ("execute", ("DELETE FROM permissions WHERE key = 'runtime.assets.manage'",)),
        ("drop_table", ("runtime_assets",)),
    ]
