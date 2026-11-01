from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy import Connection, create_engine, text
from tests.integration.test_generation_schema import (
    make_job,
    make_private_skill,
    make_skill_version,
    make_system_skill,
    vector_of,
)
from tests.integration.test_media_schema import (
    column_value,
    constraint_names,
    count,
    delete_actions,
    delete_user,
    digest,
    index_definition,
    index_names,
    insert,
    make_asset,
    make_user,
    rejected,
    token,
    update,
)

from motionile.core.config import PSYCOPG_SCHEME, with_driver
from motionile.models import metadata

NOW = datetime(2026, 10, 31, 12, 0, tzinfo=UTC)

EXPECTED_CONSTRAINTS = {
    "memories": {
        "pk_memories",
        "fk_memories_user_id_users",
        "ck_memories_kind",
        "ck_memories_status",
        "ck_memories_source",
        "ck_memories_content_length",
        "ck_memories_source_ref_length",
        "ck_memories_embedding_has_model",
    },
    "rag_sources": {
        "pk_rag_sources",
        "fk_rag_sources_user_id_users",
        "fk_rag_sources_job_id_jobs",
        "fk_rag_sources_asset_id_assets",
        "uq_rag_sources_id_user_id",
        "ck_rag_sources_kind",
        "ck_rag_sources_status",
        "ck_rag_sources_shape",
        "ck_rag_sources_web_has_job",
        "ck_rag_sources_web_expires",
        "ck_rag_sources_content_sha256_length",
        "ck_rag_sources_uri_length",
        "ck_rag_sources_title_length",
        "ck_rag_sources_content_type_length",
        "ck_rag_sources_byte_size_non_negative",
        "ck_rag_sources_chunk_count_non_negative",
        "ck_rag_sources_token_count_non_negative",
        "ck_rag_sources_error_code_format",
        "ck_rag_sources_error_length",
    },
    "rag_chunks": {
        "pk_rag_chunks",
        "fk_rag_chunks_source_id_user_id_rag_sources",
        "fk_rag_chunks_user_id_users",
        "uq_rag_chunks_source_id_position",
        "ck_rag_chunks_position_non_negative",
        "ck_rag_chunks_token_count_positive",
        "ck_rag_chunks_content_length",
        "ck_rag_chunks_heading_length",
    },
    "job_feedback": {
        "pk_job_feedback",
        "fk_job_feedback_job_id_jobs",
        "fk_job_feedback_user_id_users",
        "uq_job_feedback_job_id_user_id",
        "ck_job_feedback_rating",
        "ck_job_feedback_tags_size",
        "ck_job_feedback_comment_length",
    },
    "job_memories": {
        "pk_job_memories",
        "fk_job_memories_job_id_jobs",
        "fk_job_memories_memory_id_memories",
    },
    "job_sources": {
        "pk_job_sources",
        "fk_job_sources_job_id_jobs",
        "fk_job_sources_source_id_rag_sources",
        "uq_job_sources_job_id_position",
        "ck_job_sources_kind",
        "ck_job_sources_position_non_negative",
        "ck_job_sources_title_length",
        "ck_job_sources_uri_length",
    },
    "job_skills": {
        "pk_job_skills",
        "fk_job_skills_job_id_jobs",
        "fk_job_skills_skill_version_id_skill_versions",
        "ck_job_skills_selection",
    },
}
EXPECTED_INDEXES = {
    "memories": {"ix_memories_user_id_status_created_at", "ix_memories_embedding"},
    "rag_sources": {
        "ix_rag_sources_user_id_created_at",
        "ix_rag_sources_asset_id",
        "ix_rag_sources_job_id",
        "ix_rag_sources_user_id_content_sha256",
        "ix_rag_sources_user_id_uri",
        "ix_rag_sources_expires_at",
    },
    "rag_chunks": {"ix_rag_chunks_user_id", "ix_rag_chunks_content_tsv", "ix_rag_chunks_embedding"},
    "job_feedback": {"ix_job_feedback_user_id", "ix_job_feedback_created_at"},
    "job_memories": {"ix_job_memories_memory_id"},
    "job_sources": {"ix_job_sources_source_id"},
    "job_skills": {"ix_job_skills_skill_version_id"},
}
EXPECTED_PARTIAL_INDEXES = [
    ("ix_rag_sources_user_id_content_sha256", "job_id IS NULL"),
    ("ix_rag_sources_user_id_content_sha256", "content_sha256 IS NOT NULL"),
    ("ix_rag_sources_user_id_uri", "kind = 'url'"),
    ("ix_rag_sources_expires_at", "expires_at IS NOT NULL"),
]
EXPECTED_DELETE_ACTIONS = {
    "fk_memories_user_id_users": "CASCADE",
    "fk_rag_sources_user_id_users": "CASCADE",
    "fk_rag_sources_job_id_jobs": "CASCADE",
    "fk_rag_sources_asset_id_assets": "NO ACTION",
    "fk_rag_chunks_source_id_user_id_rag_sources": "CASCADE",
    "fk_rag_chunks_user_id_users": "CASCADE",
    "fk_job_feedback_job_id_jobs": "CASCADE",
    "fk_job_feedback_user_id_users": "CASCADE",
    "fk_job_memories_job_id_jobs": "CASCADE",
    "fk_job_memories_memory_id_memories": "CASCADE",
    "fk_job_sources_job_id_jobs": "CASCADE",
    "fk_job_sources_source_id_rag_sources": "SET NULL",
    "fk_job_skills_job_id_jobs": "CASCADE",
    "fk_job_skills_skill_version_id_skill_versions": "NO ACTION",
    "fk_skill_versions_overridden_by_users": "SET NULL",
}
MODELLED_TABLES = [*EXPECTED_CONSTRAINTS, "user_preferences", "skills", "skill_versions"]


@pytest.fixture
def connection(migrated_database_url: str) -> Iterator[Connection]:
    engine = create_engine(with_driver(migrated_database_url, PSYCOPG_SCHEME))
    with engine.connect() as opened:
        transaction = opened.begin()
        yield opened
        transaction.rollback()
    engine.dispose()


def make_memory(connection: Connection, user_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "user_id": user_id,
        "kind": "preference",
        "content": "Prefers short videos with examples from cooking.",
        "status": "active",
        "source": "user",
    }
    return insert(connection, "memories", **{**values, **overrides})


def make_url_source(connection: Connection, user_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {"user_id": user_id, "kind": "url", "uri": f"https://example.com/{token()}"}
    return insert(connection, "rag_sources", **{**values, **overrides})


def make_document_source(connection: Connection, user_id: UUID, **overrides: Any) -> UUID:
    asset_id = make_asset(connection, user_id, kind="knowledge_document", storage_key=f"knowledge/{token()}.pdf")
    values: dict[str, Any] = {"user_id": user_id, "kind": "document", "asset_id": asset_id}
    return insert(connection, "rag_sources", **{**values, **overrides})


def make_web_source(connection: Connection, user_id: UUID, job_id: UUID | None, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "user_id": user_id,
        "job_id": job_id,
        "kind": "web",
        "uri": f"https://news.example.com/{token()}",
        "expires_at": NOW,
    }
    return insert(connection, "rag_sources", **{**values, **overrides})


def make_chunk(connection: Connection, source_id: UUID, user_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "source_id": source_id,
        "user_id": user_id,
        "position": 0,
        "content": "The quick brown fox jumps over the lazy dog.",
        "token_count": 10,
        "embedding": vector_of(1.0),
        "model": "test-model",
    }
    return insert(connection, "rag_chunks", **{**values, **overrides})


def make_feedback(connection: Connection, job_id: UUID, user_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {"job_id": job_id, "user_id": user_id, "rating": 4}
    return insert(connection, "job_feedback", **{**values, **overrides})


def make_job_source(connection: Connection, job_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {"job_id": job_id, "kind": "web", "title": "A page", "position": 0}
    return insert(connection, "job_sources", **{**values, **overrides})


@pytest.mark.parametrize("table", sorted(EXPECTED_CONSTRAINTS))
def test_every_constraint_of_the_memory_tables_exists_with_its_documented_name(
    connection: Connection, table: str
) -> None:
    assert constraint_names(connection, table) == EXPECTED_CONSTRAINTS[table]


@pytest.mark.parametrize("table", sorted(EXPECTED_INDEXES))
def test_every_index_of_the_memory_tables_exists_with_its_documented_name(connection: Connection, table: str) -> None:
    assert index_names(connection, table) == EXPECTED_INDEXES[table]


@pytest.mark.parametrize(("name", "predicate"), EXPECTED_PARTIAL_INDEXES)
def test_partial_indexes_carry_their_predicates(connection: Connection, name: str, predicate: str) -> None:
    assert predicate in index_definition(connection, name)


def test_every_foreign_key_chooses_its_delete_action_explicitly(connection: Connection) -> None:
    actions = delete_actions(connection)

    assert {name: actions[name] for name in EXPECTED_DELETE_ACTIONS} == EXPECTED_DELETE_ACTIONS


@pytest.mark.parametrize("table", MODELLED_TABLES)
def test_the_models_agree_with_the_migrated_columns(connection: Connection, table: str) -> None:
    query = text(
        "SELECT column_name, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = :table"
    )
    migrated = {name: nullable == "YES" for name, nullable in connection.execute(query, {"table": table}).all()}
    modelled = {column.name: bool(column.nullable) for column in metadata.tables[table].columns}

    assert migrated == modelled


def test_the_preference_constraint_exists(connection: Connection) -> None:
    assert "ck_user_preferences_web_search_default" in constraint_names(connection, "user_preferences")


@pytest.mark.parametrize(
    ("table", "index", "operator_class"),
    [
        ("memories", "ix_memories_embedding", "vector_cosine_ops"),
        ("rag_chunks", "ix_rag_chunks_embedding", "vector_cosine_ops"),
    ],
)
def test_embeddings_use_hnsw_cosine_indexes(
    connection: Connection, table: str, index: str, operator_class: str
) -> None:
    definition = index_definition(connection, index)

    assert "hnsw" in definition
    assert operator_class in definition
    assert "m='16'" in definition
    assert "ef_construction='64'" in definition
    assert table in definition


def test_the_chunk_text_index_is_a_gin_index_on_the_generated_vector(connection: Connection) -> None:
    definition = index_definition(connection, "ix_rag_chunks_content_tsv")

    assert "gin" in definition
    assert "content_tsv" in definition


def test_a_memory_needs_an_explicit_status(connection: Connection) -> None:
    user_id = make_user(connection)

    with rejected(connection, 'null value in column "status"'):
        connection.execute(
            text("INSERT INTO memories (id, user_id, kind, content, source) VALUES (:id, :user, 'fact', 'x', 'user')"),
            {"id": uuid4(), "user": user_id},
        )


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"kind": "opinion"}, "ck_memories_kind"),
        ({"status": "pending"}, "ck_memories_status"),
        ({"source": "model"}, "ck_memories_source"),
        ({"content": ""}, "ck_memories_content_length"),
        ({"content": "c" * 501}, "ck_memories_content_length"),
        ({"source_ref": ""}, "ck_memories_source_ref_length"),
        ({"source_ref": "r" * 129}, "ck_memories_source_ref_length"),
        ({"embedding": vector_of(1.0)}, "ck_memories_embedding_has_model"),
        ({"model": "test-model"}, "ck_memories_embedding_has_model"),
    ],
)
def test_memory_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_memory(connection, make_user(connection), **overrides)


@pytest.mark.parametrize("kind", ["preference", "fact", "episodic"])
@pytest.mark.parametrize("status", ["proposed", "active", "rejected"])
@pytest.mark.parametrize("source", ["user", "job", "feedback", "import"])
def test_every_documented_memory_value_is_accepted(connection: Connection, kind: str, status: str, source: str) -> None:
    make_memory(connection, make_user(connection), kind=kind, status=status, source=source)


def test_a_memory_holds_five_hundred_characters_and_an_embedding_with_its_model(connection: Connection) -> None:
    user_id = make_user(connection)

    memory_id = make_memory(
        connection, user_id, content="c" * 500, embedding=vector_of(1.0), model="test-model", source_ref=token()
    )

    assert column_value(connection, "memories", memory_id, "content") == "c" * 500
    assert column_value(connection, "memories", memory_id, "last_used_at") is None


def test_deleting_a_user_deletes_the_memories(connection: Connection) -> None:
    user_id = make_user(connection)
    memory_id = make_memory(connection, user_id)

    delete_user(connection, user_id)

    assert count(connection, "memories", memory_id) == 0


def test_a_memory_belongs_to_an_existing_user(connection: Connection) -> None:
    with rejected(connection, "fk_memories_user_id_users"):
        make_memory(connection, uuid4())


def test_memories_are_recalled_by_cosine_distance_within_one_owner(connection: Connection) -> None:
    owner, other = make_user(connection), make_user(connection)
    near = make_memory(connection, owner, embedding=vector_of(1.0), model="test-model")
    opposite = [0.0, 1.0, *([0.0] * (len(vector_of(1.0)) - 2))]
    make_memory(connection, owner, embedding=opposite, model="test-model")
    make_memory(connection, other, embedding=vector_of(1.0), model="test-model")
    table = metadata.tables["memories"]

    nearest = connection.execute(
        sa.select(table.c.id)
        .where(table.c.user_id == owner)
        .order_by(table.c.embedding.cosine_distance(vector_of(1.0)))
        .limit(1)
    ).scalar_one()

    assert nearest == near


def test_a_new_url_source_starts_pending_with_empty_counters(connection: Connection) -> None:
    source_id = make_url_source(connection, make_user(connection))

    assert column_value(connection, "rag_sources", source_id, "status") == "pending"
    assert column_value(connection, "rag_sources", source_id, "chunk_count") == 0
    assert column_value(connection, "rag_sources", source_id, "token_count") == 0
    assert column_value(connection, "rag_sources", source_id, "job_id") is None


@pytest.mark.parametrize("status", ["pending", "ingesting", "ready", "failed"])
def test_every_documented_source_status_is_accepted(connection: Connection, status: str) -> None:
    make_url_source(connection, make_user(connection), status=status)


def test_the_retired_processing_status_is_rejected(connection: Connection) -> None:
    with rejected(connection, "ck_rag_sources_status"):
        make_url_source(connection, make_user(connection), status="processing")


def test_each_source_kind_needs_its_own_fields(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)

    with rejected(connection, "ck_rag_sources_shape"):
        insert(connection, "rag_sources", user_id=user_id, kind="url")
    with rejected(connection, "ck_rag_sources_shape"):
        insert(connection, "rag_sources", user_id=user_id, kind="document", uri="https://example.com/a.pdf")
    with rejected(connection, "ck_rag_sources_shape"):
        insert(connection, "rag_sources", user_id=user_id, kind="web", job_id=job_id, expires_at=NOW)
    with rejected(connection, "ck_rag_sources_kind"):
        insert(connection, "rag_sources", user_id=user_id, kind="feed", uri="https://example.com/rss")


def test_a_web_source_belongs_to_a_job_and_expires(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)

    with rejected(connection, "ck_rag_sources_shape"):
        make_web_source(connection, user_id, None)
    with rejected(connection, "ck_rag_sources_web_expires"):
        make_web_source(connection, user_id, job_id, expires_at=None)
    web_id = make_web_source(connection, user_id, job_id)

    assert column_value(connection, "rag_sources", web_id, "job_id") == job_id
    assert column_value(connection, "rag_sources", web_id, "expires_at") == NOW


def test_only_a_web_source_may_carry_a_job(connection: Connection) -> None:
    user_id = make_user(connection)

    with rejected(connection, "ck_rag_sources_web_has_job"):
        make_url_source(connection, user_id, job_id=make_job(connection, user_id))


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"content_sha256": b"short"}, "ck_rag_sources_content_sha256_length"),
        ({"uri": "https://example.com/" + "u" * 2048}, "ck_rag_sources_uri_length"),
        ({"title": ""}, "ck_rag_sources_title_length"),
        ({"title": "t" * 501}, "ck_rag_sources_title_length"),
        ({"content_type": "c" * 256}, "ck_rag_sources_content_type_length"),
        ({"byte_size": -1}, "ck_rag_sources_byte_size_non_negative"),
        ({"chunk_count": -1}, "ck_rag_sources_chunk_count_non_negative"),
        ({"token_count": -1}, "ck_rag_sources_token_count_non_negative"),
        ({"error_code": "Not Valid"}, "ck_rag_sources_error_code_format"),
        ({"error": "e" * 2001}, "ck_rag_sources_error_length"),
    ],
)
def test_source_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_url_source(connection, make_user(connection), **overrides)


def test_a_user_keeps_one_library_source_per_content_hash(connection: Connection) -> None:
    user_id = make_user(connection)
    content = digest()
    make_url_source(connection, user_id, content_sha256=content)

    with rejected(connection, "ix_rag_sources_user_id_content_sha256"):
        make_document_source(connection, user_id, content_sha256=content)
    make_document_source(connection, make_user(connection), content_sha256=content)
    make_url_source(connection, user_id, content_sha256=digest())
    make_url_source(connection, user_id)
    make_url_source(connection, user_id)


def test_web_sources_do_not_compete_with_the_library_for_a_content_hash(connection: Connection) -> None:
    user_id = make_user(connection)
    content = digest()
    make_url_source(connection, user_id, content_sha256=content)

    first = make_web_source(connection, user_id, make_job(connection, user_id), content_sha256=content)
    second = make_web_source(connection, user_id, make_job(connection, user_id), content_sha256=content)

    assert first != second


def test_a_user_keeps_one_source_per_url(connection: Connection) -> None:
    user_id = make_user(connection)
    make_url_source(connection, user_id, uri="https://example.com/article")

    with rejected(connection, "ix_rag_sources_user_id_uri"):
        make_url_source(connection, user_id, uri="https://example.com/article")
    make_url_source(connection, make_user(connection), uri="https://example.com/article")


def test_web_sources_may_share_a_uri_with_the_library_and_with_each_other(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)
    make_url_source(connection, user_id, uri="https://example.com/article")

    make_web_source(connection, user_id, job_id, uri="https://example.com/article")
    make_web_source(connection, user_id, make_job(connection, user_id), uri="https://example.com/article")


def test_deleting_a_job_deletes_its_web_sources_but_keeps_library_sources(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)
    library = make_url_source(connection, user_id)
    web = make_web_source(connection, user_id, job_id)

    connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_id})

    assert count(connection, "rag_sources", web) == 0
    assert count(connection, "rag_sources", library) == 1


def test_a_stored_document_cannot_lose_its_asset(connection: Connection) -> None:
    user_id = make_user(connection)
    source_id = make_document_source(connection, user_id)
    asset_id = column_value(connection, "rag_sources", source_id, "asset_id")

    with rejected(connection, "fk_rag_sources_asset_id_assets"):
        connection.execute(text("DELETE FROM assets WHERE id = :id"), {"id": asset_id})


def test_deleting_a_user_deletes_documents_with_their_assets_and_chunks(connection: Connection) -> None:
    user_id = make_user(connection)
    source_id = make_document_source(connection, user_id)
    chunk_id = make_chunk(connection, source_id, user_id)

    delete_user(connection, user_id)

    assert count(connection, "rag_sources", source_id) == 0
    assert count(connection, "rag_chunks", chunk_id) == 0


def test_the_document_asset_kind_is_accepted(connection: Connection) -> None:
    asset_id = make_asset(connection, make_user(connection), kind="knowledge_document", storage_key=f"k/{token()}.pdf")

    assert column_value(connection, "assets", asset_id, "kind") == "knowledge_document"


def test_a_chunk_starts_unflagged_and_gets_its_search_vector_from_postgres(connection: Connection) -> None:
    user_id = make_user(connection)
    chunk_id = make_chunk(connection, make_url_source(connection, user_id), user_id)

    assert column_value(connection, "rag_chunks", chunk_id, "flagged") is False
    assert column_value(connection, "rag_chunks", chunk_id, "heading") is None
    matches = text(
        "SELECT content_tsv @@ to_tsquery('simple', :term) FROM rag_chunks WHERE id = :id",
    )
    assert connection.execute(matches, {"term": "fox", "id": chunk_id}).scalar_one() is True
    assert connection.execute(matches, {"term": "cat", "id": chunk_id}).scalar_one() is False


def test_the_search_vector_follows_the_content(connection: Connection) -> None:
    user_id = make_user(connection)
    chunk_id = make_chunk(connection, make_url_source(connection, user_id), user_id)

    update(connection, "rag_chunks", chunk_id, content="Quantum entanglement links particles.")

    matches = text("SELECT content_tsv @@ to_tsquery('simple', :term) FROM rag_chunks WHERE id = :id")
    assert connection.execute(matches, {"term": "entanglement", "id": chunk_id}).scalar_one() is True
    assert connection.execute(matches, {"term": "fox", "id": chunk_id}).scalar_one() is False


def test_the_search_vector_cannot_be_written(connection: Connection) -> None:
    user_id = make_user(connection)
    chunk_id = make_chunk(connection, make_url_source(connection, user_id), user_id)

    with rejected(connection, "content_tsv"):
        connection.execute(
            text("UPDATE rag_chunks SET content_tsv = to_tsvector('simple', 'x') WHERE id = :id"), {"id": chunk_id}
        )


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"position": -1}, "ck_rag_chunks_position_non_negative"),
        ({"token_count": 0}, "ck_rag_chunks_token_count_positive"),
        ({"content": ""}, "ck_rag_chunks_content_length"),
        ({"content": "c" * 20_001}, "ck_rag_chunks_content_length"),
        ({"heading": ""}, "ck_rag_chunks_heading_length"),
        ({"heading": "h" * 501}, "ck_rag_chunks_heading_length"),
    ],
)
def test_chunk_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    user_id = make_user(connection)
    source_id = make_url_source(connection, user_id)

    with rejected(connection, constraint):
        make_chunk(connection, source_id, user_id, **overrides)


def test_a_source_has_one_chunk_per_position(connection: Connection) -> None:
    user_id = make_user(connection)
    source_id = make_url_source(connection, user_id)
    make_chunk(connection, source_id, user_id, position=0)

    with rejected(connection, "uq_rag_chunks_source_id_position"):
        make_chunk(connection, source_id, user_id, position=0)
    make_chunk(connection, source_id, user_id, position=1)


def test_a_chunk_must_carry_the_owner_of_its_source(connection: Connection) -> None:
    owner, other = make_user(connection), make_user(connection)
    source_id = make_url_source(connection, owner)

    with rejected(connection, "fk_rag_chunks_source_id_user_id_rag_sources"):
        make_chunk(connection, source_id, other)
    assert count(connection, "rag_chunks", make_chunk(connection, source_id, owner)) == 1


def test_a_chunk_needs_a_vector_of_the_configured_size(connection: Connection) -> None:
    user_id = make_user(connection)
    source_id = make_url_source(connection, user_id)

    with rejected(connection, "dimensions"):
        make_chunk(connection, source_id, user_id, embedding=[1.0, 2.0])


def test_deleting_a_source_deletes_its_chunks(connection: Connection) -> None:
    user_id = make_user(connection)
    source_id = make_url_source(connection, user_id)
    chunk_id = make_chunk(connection, source_id, user_id)

    connection.execute(text("DELETE FROM rag_sources WHERE id = :id"), {"id": source_id})

    assert count(connection, "rag_chunks", chunk_id) == 0


def test_retrieval_filtered_by_owner_never_returns_another_owners_chunks(connection: Connection) -> None:
    owner, other = make_user(connection), make_user(connection)
    own_chunk = make_chunk(connection, make_url_source(connection, owner), owner)
    make_chunk(connection, make_url_source(connection, other), other)
    table = metadata.tables["rag_chunks"]

    nearest = connection.execute(
        sa.select(table.c.id)
        .where(table.c.user_id == owner)
        .order_by(table.c.embedding.cosine_distance(vector_of(1.0)))
        .limit(5)
    ).scalars()

    assert list(nearest) == [own_chunk]


def test_feedback_is_one_row_per_job_and_user(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)
    make_feedback(connection, job_id, user_id)

    with rejected(connection, "uq_job_feedback_job_id_user_id"):
        make_feedback(connection, job_id, user_id)
    make_feedback(connection, make_job(connection, user_id), user_id)
    make_feedback(connection, job_id, make_user(connection))


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"rating": 0}, "ck_job_feedback_rating"),
        ({"rating": 6}, "ck_job_feedback_rating"),
        ({"tags": [f"tag{index}" for index in range(9)]}, "ck_job_feedback_tags_size"),
        ({"comment": "c" * 1001}, "ck_job_feedback_comment_length"),
    ],
)
def test_feedback_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    user_id = make_user(connection)

    with rejected(connection, constraint):
        make_feedback(connection, make_job(connection, user_id), user_id, **overrides)


def test_feedback_keeps_up_to_eight_tags_and_a_comment(connection: Connection) -> None:
    user_id = make_user(connection)
    tags = [f"tag{index}" for index in range(8)]

    feedback_id = make_feedback(
        connection, make_job(connection, user_id), user_id, rating=5, tags=tags, comment="c" * 1000
    )

    assert column_value(connection, "job_feedback", feedback_id, "tags") == tags
    assert column_value(connection, "job_feedback", feedback_id, "rating") == 5


def test_feedback_without_tags_defaults_to_an_empty_list(connection: Connection) -> None:
    user_id = make_user(connection)

    feedback_id = make_feedback(connection, make_job(connection, user_id), user_id)

    assert column_value(connection, "job_feedback", feedback_id, "tags") == []
    assert column_value(connection, "job_feedback", feedback_id, "comment") is None


def test_deleting_a_job_deletes_its_feedback_and_a_user_their_feedback(connection: Connection) -> None:
    user_id, other_id = make_user(connection), make_user(connection)
    job_id = make_job(connection, user_id)
    own = make_feedback(connection, job_id, user_id)
    foreign = make_feedback(connection, make_job(connection, other_id), other_id)

    connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_id})
    delete_user(connection, other_id)

    assert count(connection, "job_feedback", own) == 0
    assert count(connection, "job_feedback", foreign) == 0


def test_a_job_records_each_memory_once_and_deleting_a_memory_removes_the_record(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)
    memory_id = make_memory(connection, user_id)
    kept = make_memory(connection, user_id)
    insert(connection, "job_memories", job_id=job_id, memory_id=memory_id)
    insert(connection, "job_memories", job_id=job_id, memory_id=kept)

    with rejected(connection, "pk_job_memories"):
        insert(connection, "job_memories", job_id=job_id, memory_id=memory_id)
    connection.execute(text("DELETE FROM memories WHERE id = :id"), {"id": memory_id})

    remaining = connection.execute(
        text("SELECT memory_id FROM job_memories WHERE job_id = :job"), {"job": job_id}
    ).scalars()
    assert list(remaining) == [kept]
    assert count(connection, "memories", kept) == 1


def test_deleting_a_job_removes_the_memories_record_and_keeps_the_memories(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)
    memory_id = make_memory(connection, user_id)
    insert(connection, "job_memories", job_id=job_id, memory_id=memory_id)

    connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_id})

    assert count(connection, "memories", memory_id) == 1
    assert (
        connection.execute(
            text("SELECT count(*) FROM job_memories WHERE memory_id = :id"), {"id": memory_id}
        ).scalar_one()
        == 0
    )


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"kind": "feed"}, "ck_job_sources_kind"),
        ({"position": -1}, "ck_job_sources_position_non_negative"),
        ({"title": "t" * 501}, "ck_job_sources_title_length"),
        ({"uri": "https://example.com/" + "u" * 2048}, "ck_job_sources_uri_length"),
    ],
)
def test_job_source_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    job_id = make_job(connection, make_user(connection))

    with rejected(connection, constraint):
        make_job_source(connection, job_id, **overrides)


def test_a_job_lists_its_sources_in_distinct_positions(connection: Connection) -> None:
    job_id = make_job(connection, make_user(connection))
    make_job_source(connection, job_id, position=0)

    with rejected(connection, "uq_job_sources_job_id_position"):
        make_job_source(connection, job_id, position=0)
    make_job_source(connection, job_id, position=1)
    make_job_source(connection, make_job(connection, make_user(connection)), position=0)


def test_a_job_source_keeps_its_snapshot_when_the_source_is_purged(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)
    source_id = make_web_source(connection, user_id, make_job(connection, user_id))
    snapshot = make_job_source(
        connection, job_id, source_id=source_id, title="Original title", uri="https://news.example.com/a"
    )

    connection.execute(text("DELETE FROM rag_sources WHERE id = :id"), {"id": source_id})

    assert column_value(connection, "job_sources", snapshot, "source_id") is None
    assert column_value(connection, "job_sources", snapshot, "title") == "Original title"
    assert column_value(connection, "job_sources", snapshot, "uri") == "https://news.example.com/a"


def test_deleting_a_job_deletes_its_source_snapshots(connection: Connection) -> None:
    job_id = make_job(connection, make_user(connection))
    snapshot = make_job_source(connection, job_id)

    connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_id})

    assert count(connection, "job_sources", snapshot) == 0


def test_a_job_records_each_skill_version_once_as_pinned_or_routed(connection: Connection) -> None:
    job_id = make_job(connection, make_user(connection))
    version_id = make_skill_version(connection, make_system_skill(connection))
    insert(connection, "job_skills", job_id=job_id, skill_version_id=version_id, selection="pinned")

    with rejected(connection, "pk_job_skills"):
        insert(connection, "job_skills", job_id=job_id, skill_version_id=version_id, selection="routed")
    other_version = make_skill_version(connection, make_system_skill(connection))
    with rejected(connection, "ck_job_skills_selection"):
        insert(connection, "job_skills", job_id=job_id, skill_version_id=other_version, selection="user")
    insert(connection, "job_skills", job_id=job_id, skill_version_id=other_version, selection="routed")


def test_a_used_skill_version_cannot_be_deleted_while_a_job_records_it(connection: Connection) -> None:
    job_id = make_job(connection, make_user(connection))
    version_id = make_skill_version(connection, make_system_skill(connection))
    insert(connection, "job_skills", job_id=job_id, skill_version_id=version_id, selection="routed")

    with rejected(connection, "fk_job_skills_skill_version_id_skill_versions"):
        connection.execute(text("DELETE FROM skill_versions WHERE id = :id"), {"id": version_id})


def test_deleting_a_user_succeeds_although_their_job_used_their_skill(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)
    version_id = make_skill_version(connection, make_private_skill(connection, user_id))
    insert(connection, "job_skills", job_id=job_id, skill_version_id=version_id, selection="pinned")

    delete_user(connection, user_id)

    assert count(connection, "skill_versions", version_id) == 0
    assert count(connection, "jobs", job_id) == 0


def test_preferences_default_to_remembering_and_automatic_web_search(connection: Connection) -> None:
    user_id = make_user(connection)
    insert(connection, "user_preferences", user_id=user_id)

    assert column_value(connection, "user_preferences", user_id, "memory_enabled") is True
    assert column_value(connection, "user_preferences", user_id, "web_search_default") == "auto"


@pytest.mark.parametrize("mode", ["auto", "on", "off"])
def test_every_web_search_default_is_accepted(connection: Connection, mode: str) -> None:
    user_id = make_user(connection)

    insert(connection, "user_preferences", user_id=user_id, web_search_default=mode, memory_enabled=False)

    assert column_value(connection, "user_preferences", user_id, "web_search_default") == mode
    assert column_value(connection, "user_preferences", user_id, "memory_enabled") is False


def test_an_unknown_web_search_default_is_rejected(connection: Connection) -> None:
    with rejected(connection, "ck_user_preferences_web_search_default"):
        insert(connection, "user_preferences", user_id=make_user(connection), web_search_default="always")


def make_passed_version(connection: Connection, skill_id: UUID, **overrides: Any) -> UUID:
    return make_skill_version(connection, skill_id, scan_status="passed", scanned_at=NOW, **overrides)


def test_a_skill_version_starts_without_activation_override_or_warnings(connection: Connection) -> None:
    version_id = make_skill_version(connection, make_system_skill(connection))

    assert column_value(connection, "skill_versions", version_id, "activated_at") is None
    assert column_value(connection, "skill_versions", version_id, "override_reason") is None
    assert column_value(connection, "skill_versions", version_id, "overridden_by") is None
    assert column_value(connection, "skill_versions", version_id, "warnings") == []


@pytest.mark.parametrize("layer", ["style", "visual", "domain"])
def test_every_skill_layer_is_accepted(connection: Connection, layer: str) -> None:
    skill_id = make_system_skill(connection, layer=layer)

    make_skill_version(connection, skill_id, layer=layer)


def test_a_skill_and_its_version_need_a_layer(connection: Connection) -> None:
    with rejected(connection, 'null value in column "layer"'):
        connection.execute(
            text(
                "INSERT INTO skills (id, slug, name, description, visibility) "
                "VALUES (:id, 'no-layer', 'No layer', 'Missing the layer.', 'system')"
            ),
            {"id": uuid4()},
        )


def test_an_admin_override_records_who_and_why_on_a_passed_version(connection: Connection) -> None:
    admin_id = make_user(connection)
    skill_id = make_private_skill(connection, make_user(connection))

    version_id = make_passed_version(
        connection,
        skill_id,
        override_reason="Reviewed by hand: the finding is a false positive.",
        overridden_by=admin_id,
    )

    assert column_value(connection, "skill_versions", version_id, "overridden_by") == admin_id


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"override_reason": ""}, "ck_skill_versions_override_reason_length"),
        ({"override_reason": "r" * 1001}, "ck_skill_versions_override_reason_length"),
        ({"warnings": {}}, "ck_skill_versions_warnings_array"),
    ],
)
def test_skill_version_phase_ten_value_checks(
    connection: Connection, overrides: dict[str, Any], constraint: str
) -> None:
    with rejected(connection, constraint):
        make_passed_version(connection, make_system_skill(connection), **overrides)


def test_an_override_needs_a_passed_version(connection: Connection) -> None:
    skill_id = make_system_skill(connection)

    with rejected(connection, "ck_skill_versions_override_only_when_passed"):
        make_skill_version(connection, skill_id, override_reason="Looks fine.")
    with rejected(connection, "ck_skill_versions_override_only_when_passed"):
        make_skill_version(connection, skill_id, scan_status="flagged", scanned_at=NOW, override_reason="Looks fine.")


def test_an_overriding_admin_needs_a_reason(connection: Connection) -> None:
    admin_id = make_user(connection)

    with rejected(connection, "ck_skill_versions_override_has_reason"):
        make_passed_version(connection, make_system_skill(connection), overridden_by=admin_id)


def test_deleting_the_overriding_admin_keeps_the_version_and_its_reason(connection: Connection) -> None:
    admin_id = make_user(connection)
    version_id = make_passed_version(
        connection,
        make_private_skill(connection, make_user(connection)),
        override_reason="Reviewed by hand.",
        overridden_by=admin_id,
    )

    delete_user(connection, admin_id)

    assert column_value(connection, "skill_versions", version_id, "overridden_by") is None
    assert column_value(connection, "skill_versions", version_id, "override_reason") == "Reviewed by hand."


def test_activation_time_is_recorded_on_the_version(connection: Connection) -> None:
    version_id = make_passed_version(connection, make_system_skill(connection), activated_at=NOW)

    assert column_value(connection, "skill_versions", version_id, "activated_at") == NOW
