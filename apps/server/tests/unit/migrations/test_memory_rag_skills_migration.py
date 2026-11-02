import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from sqlalchemy.sql.schema import SchemaItem

from motionile.core.config import get_settings

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "versions" / "20261031_0008_memory_rag_skills.py"


class StubResult:
    def __init__(self, version: str | None) -> None:
        self._version = version

    def scalar_one_or_none(self) -> str | None:
        return self._version


class StubConnection:
    def __init__(self, version: str | None) -> None:
        self._version = version
        self.statements: list[str] = []

    def execute(self, statement: object) -> StubResult:
        self.statements.append(str(statement))
        return StubResult(self._version)


class StubOp:
    def __init__(self, version: str | None) -> None:
        self.connection = StubConnection(version)

    def get_bind(self) -> StubConnection:
        return self.connection


def load_migration() -> ModuleType:
    specification = importlib.util.spec_from_file_location("migration_0008", MIGRATION)
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


@pytest.fixture
def migration() -> ModuleType:
    return load_migration()


def test_the_revision_follows_the_generation_revision(migration: ModuleType) -> None:
    assert migration.revision == "0008"
    assert migration.down_revision == "0007"
    assert callable(migration.upgrade)
    assert callable(migration.downgrade)


def test_the_embedding_dimension_comes_from_the_settings(migration: ModuleType) -> None:
    assert get_settings().ai.embedding_dimensions == migration.EMBEDDING_DIMENSIONS


@pytest.mark.parametrize("version", ["0.8.0", "0.8.7", "0.9.0", "0.10.1", "1.0", "1.2.3"])
def test_pgvector_from_0_8_0_is_accepted(migration: ModuleType, monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    stub = StubOp(version)
    monkeypatch.setattr(migration, "op", stub)

    migration.require_pgvector()

    assert len(stub.connection.statements) == 1
    assert "pg_extension" in stub.connection.statements[0]


@pytest.mark.parametrize("version", ["0.7.4", "0.7.0", "0.5.1", "0.0.9", "0.7"])
def test_an_older_pgvector_stops_the_migration(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    monkeypatch.setattr(migration, "op", StubOp(version))

    with pytest.raises(RuntimeError, match=rf"pgvector 0\.8\.0 or newer .* found {version}"):
        migration.require_pgvector()


def test_a_missing_extension_stops_the_migration(migration: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(migration, "op", StubOp(None))

    with pytest.raises(RuntimeError, match="vector extension is not installed"):
        migration.require_pgvector()


class RecordingOp:
    def __init__(self) -> None:
        self.metadata = sa.MetaData()

    @staticmethod
    def f(name: str) -> str:
        return name

    def create_table(self, name: str, *elements: SchemaItem) -> None:
        sa.Table(name, self.metadata, *elements)

    def create_index(self, *arguments: object, **options: object) -> None:
        del arguments, options


def created_tables(migration: ModuleType, monkeypatch: pytest.MonkeyPatch) -> dict[str, sa.Table]:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)
    migration.create_rag_sources()
    migration.create_rag_chunks()
    return dict(recorder.metadata.tables)


def test_a_chunk_is_tied_to_its_source_and_that_sources_owner(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    chunks = created_tables(migration, monkeypatch)["rag_chunks"]

    foreign_keys = {item.name: item for item in chunks.constraints if isinstance(item, sa.ForeignKeyConstraint)}
    composite = foreign_keys["fk_rag_chunks_source_id_user_id_rag_sources"]
    assert [column.name for column in composite.columns] == ["source_id", "user_id"]
    assert [element.target_fullname for element in composite.elements] == ["rag_sources.id", "rag_sources.user_id"]
    assert composite.ondelete == "CASCADE"
    assert "fk_rag_chunks_source_id_rag_sources" not in foreign_keys


def test_the_source_table_exposes_the_composite_key_the_chunks_point_at(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    sources = created_tables(migration, monkeypatch)["rag_sources"]

    uniques = {
        item.name: [column.name for column in item.columns]
        for item in sources.constraints
        if isinstance(item, sa.UniqueConstraint)
    }
    assert uniques == {"uq_rag_sources_id_user_id": ["id", "user_id"]}
