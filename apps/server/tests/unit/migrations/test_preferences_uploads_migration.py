import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, cast
from uuid import UUID

import pytest
import sqlalchemy as sa

from motionile.modules.access import PERMISSIONS
from motionile.modules.users import UserPreference

VERSIONS = Path(__file__).resolve().parents[3] / "migrations" / "versions"
MIGRATION = VERSIONS / "20261115_0015_preferences_uploads.py"
PREVIOUS = VERSIONS / "20261108_0012_runtime_libraries.py"
ONBOARDING_COLUMNS = ("tour_started_at", "tour_dismissed_at", "welcome_dismissed_entry_id")


def load(path: Path, name: str) -> ModuleType:
    specification = importlib.util.spec_from_file_location(name, path)
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


class RecordingOp:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...]]] = []
        self.added: dict[str, sa.Column[Any]] = {}

    def add_column(self, table: str, column: sa.Column[Any]) -> None:
        self.added[f"{table}.{column.name}"] = column
        self.calls.append(("add_column", (table, column.name)))

    def drop_column(self, table: str, name: str) -> None:
        self.calls.append(("drop_column", (table, name)))

    def bulk_insert(self, table: sa.TableClause, rows: list[dict[str, object]]) -> None:
        self.calls.append(("bulk_insert", (table.name, rows)))

    def execute(self, statement: object) -> None:
        self.calls.append(("execute", (statement,)))


@pytest.fixture
def migration() -> ModuleType:
    return load(MIGRATION, "migration_0015")


def run(migration: ModuleType, monkeypatch: pytest.MonkeyPatch, step: str) -> RecordingOp:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)
    getattr(migration, step)()
    return recorder


def test_the_revision_follows_the_mfa_revision(migration: ModuleType) -> None:
    assert migration.revision == "0015"
    assert migration.down_revision == "0013"


def test_the_onboarding_columns_are_nullable_additions_that_match_the_model(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    upgraded = run(migration, monkeypatch, "upgrade")
    table = cast("sa.Table", UserPreference.__table__)

    for name in ONBOARDING_COLUMNS:
        column = upgraded.added[f"user_preferences.{name}"]
        assert column.nullable is True
        assert column.server_default is None
        assert type(column.type) is type(table.c[name].type)
    assert cast("sa.DateTime", upgraded.added["user_preferences.tour_started_at"].type).timezone is True


def test_the_permission_continues_the_id_sequence_and_matches_the_catalog(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = load(PREVIOUS, "migration_0012_for_0015")
    upgraded = run(migration, monkeypatch, "upgrade")
    inserted = next(arguments for name, arguments in upgraded.calls if name == "bulk_insert")
    rows = cast("list[dict[str, object]]", inserted[1])
    catalog = {definition.key: definition.description for definition in PERMISSIONS}
    first_free = previous.FIRST_RUNTIME_PERMISSION_INDEX + len(previous.RUNTIME_PERMISSIONS)

    assert inserted[0] == "permissions"
    assert [row["key"] for row in rows] == ["media.usage.read"]
    assert rows[0]["description"] == catalog["media.usage.read"]
    assert rows[0]["id"] == UUID(f"0199eb00-0000-7000-8000-{first_free:012d}")


def test_the_permission_goes_to_every_role_that_held_jobs_read_all(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    upgraded = run(migration, monkeypatch, "upgrade")
    grant = str(next(arguments[0] for name, arguments in upgraded.calls if name == "execute"))

    assert "permissions.key = 'jobs.read_all'" in grant
    assert "INSERT INTO role_permissions" in grant
    assert "ON CONFLICT DO NOTHING" in grant
    assert [name for name, _ in upgraded.calls][-2:] == ["bulk_insert", "execute"]


def test_the_downgrade_removes_the_permission_and_every_added_column(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    downgraded = run(migration, monkeypatch, "downgrade")

    assert str(downgraded.calls[0][1][0]) == "DELETE FROM permissions WHERE key = 'media.usage.read'"
    dropped = {cast("str", arguments[1]) for name, arguments in downgraded.calls if name == "drop_column"}
    assert dropped == set(ONBOARDING_COLUMNS)
