from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.pagination import Cursor
from motionile.modules.memory.models import Memory
from motionile.modules.memory.repository import NewMemory, SqlMemoryRepository

USER_FILTER = "memories.user_id ="
NOW = datetime(2026, 10, 31, tzinfo=UTC)


class RecordingSession:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def record(self, statement: Any) -> None:
        compiled = statement.compile(dialect=postgresql.dialect())
        self.statements.append(str(compiled))

    async def scalar(self, statement: Any) -> None:
        self.record(statement)

    async def scalars(self, statement: Any) -> list[Any]:
        self.record(statement)
        return []

    async def execute(self, statement: Any, *args: object) -> list[Any]:
        del args
        self.record(statement)
        return []

    def add(self, instance: object) -> None:
        del instance

    async def flush(self) -> None:
        return None

    async def refresh(self, instance: object) -> None:
        del instance


def repository() -> tuple[SqlMemoryRepository, RecordingSession]:
    session = RecordingSession()
    return SqlMemoryRepository(session), session  # type: ignore[arg-type]


async def test_every_read_and_write_names_the_owner_in_its_where_clause() -> None:
    sql, session = repository()
    user_id = uuid4()
    memory_id = uuid4()
    vector: Sequence[float] = [0.1, 0.2]

    await sql.get(user_id, memory_id)
    await sql.page(user_id, "fact", "active", Cursor(NOW, memory_id), 10)
    await sql.all_of(user_id)
    await sql.count_live(user_id)
    await sql.counts(user_id)
    await sql.delete(user_id, memory_id)
    await sql.delete_many(user_id, "rejected")
    await sql.delete_many(user_id, None)
    await sql.find_by_text(user_id, "text", ("active",))
    await sql.nearest(user_id, vector, "fake-embedding", ("active",), 5)
    await sql.recent_active(user_id, 5)
    await sql.active_by_ids(user_id, [memory_id])
    await sql.touch(user_id, [memory_id], NOW)
    await sql.set_embedding(user_id, memory_id, "text", vector, "fake-embedding")
    await sql.has_origin(user_id, "job", "ref")
    await sql.memory_enabled(user_id)

    queries = [
        statement for statement in session.statements if "memories" in statement or "user_preferences" in statement
    ]
    assert len(queries) >= 16
    for statement in queries:
        assert USER_FILTER in statement or "user_preferences.user_id =" in statement, statement


async def test_a_lookup_by_ids_is_limited_to_the_owner_and_to_active_memories() -> None:
    sql, session = repository()

    await sql.active_by_ids(uuid4(), [uuid4(), uuid4()])

    (statement,) = session.statements
    assert "memories.user_id =" in statement
    assert "memories.status =" in statement
    assert "memories.id IN" in statement
    assert "UPDATE" not in statement


async def test_an_empty_lookup_by_ids_issues_no_statement() -> None:
    sql, session = repository()

    assert await sql.active_by_ids(uuid4(), []) == []
    assert session.statements == []


async def test_similarity_search_is_limited_to_the_owner_status_and_model() -> None:
    sql, session = repository()

    await sql.nearest(uuid4(), [0.1, 0.2], "fake-embedding", ("active",), 5)

    statement = next(item for item in session.statements if "<=>" in item)
    assert "memories.user_id =" in statement
    assert "memories.status IN" in statement
    assert "memories.model =" in statement
    assert "memories.embedding IS NOT NULL" in statement


async def test_the_search_turns_on_iterative_scanning_for_the_filtered_index() -> None:
    sql, session = repository()

    await sql.nearest(uuid4(), [0.1], "fake-embedding", ("active",), 5)

    assert any("hnsw.iterative_scan" in item and "relaxed_order" in item for item in session.statements)
    assert any("hnsw.max_scan_tuples" in item for item in session.statements)


async def test_touching_recalled_memories_does_not_bump_the_edit_time() -> None:
    sql, session = repository()

    await sql.touch(uuid4(), [uuid4()], NOW)

    (statement,) = [item for item in session.statements if item.startswith("UPDATE memories")]
    assert "updated_at=memories.updated_at" in statement.replace(" ", "")


async def test_an_empty_touch_issues_no_statement() -> None:
    sql, session = repository()

    await sql.touch(uuid4(), [], NOW)

    assert session.statements == []


def test_no_lookup_exists_without_an_owner() -> None:
    sql = SqlMemoryRepository(AsyncSession())
    assert not hasattr(sql, "get_any")
    assert not hasattr(sql, "by_id")


def test_new_memory_rows_carry_their_owner() -> None:
    row = NewMemory(user_id=uuid4(), kind="fact", content="x", status="active", source="user")
    assert row.user_id is not None
    assert Memory.__table__.c.user_id.nullable is False
