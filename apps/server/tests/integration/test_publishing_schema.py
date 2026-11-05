from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy import Connection, create_engine, text
from tests.integration.test_generation_schema import make_job
from tests.integration.test_media_schema import (
    column_value,
    constraint_names,
    count,
    delete_actions,
    delete_user,
    index_definition,
    index_names,
    insert,
    make_render,
    make_rendition,
    make_user,
    rejected,
    token,
    update,
)

from motionile.core.config import PSYCOPG_SCHEME, with_driver
from motionile.models import metadata

NOW = datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
PUBLISHING_TABLES = (
    "platform_specs",
    "connected_accounts",
    "account_credentials",
    "publications",
    "publication_targets",
)
DOCUMENTED_CONSTRAINTS = {
    "platform_specs": {
        "pk_platform_specs",
        "ck_platform_specs_platform_format",
        "ck_platform_specs_aspects_valid",
        "ck_platform_specs_limits_positive",
    },
    "connected_accounts": {
        "pk_connected_accounts",
        "fk_connected_accounts_user_id_users",
        "fk_connected_accounts_platform_platform_specs",
        "uq_connected_accounts_user_id_platform_external_account_id",
        "ck_connected_accounts_status",
    },
    "account_credentials": {
        "pk_account_credentials",
        "fk_account_credentials_connected_account_id_connected_accounts",
        "ck_account_credentials_nonce_length",
        "ck_account_credentials_key_version_positive",
    },
    "publications": {
        "pk_publications",
        "fk_publications_user_id_users",
        "fk_publications_job_id_jobs",
        "ck_publications_status",
        "ck_publications_scheduled_has_time",
    },
    "publication_targets": {
        "pk_publication_targets",
        "fk_publication_targets_publication_id_publications",
        "fk_publication_targets_connected_account_id_connected_accounts",
        "fk_publication_targets_platform_platform_specs",
        "fk_publication_targets_rendition_id_renditions",
        "uq_publication_targets_publication_id_connected_account_id",
        "ck_publication_targets_status",
        "ck_publication_targets_published_consistent",
        "ck_publication_targets_attempts_non_negative",
        "ck_publication_targets_settings_object",
    },
}
DOCUMENTED_INDEXES = {
    "platform_specs": set[str](),
    "connected_accounts": {
        "ix_connected_accounts_platform",
        "ix_connected_accounts_platform_provider_user_id",
        "ix_connected_accounts_status_token_expires_at",
    },
    "account_credentials": {"ix_account_credentials_key_version"},
    "publications": {
        "ix_publications_user_id_created_at",
        "ix_publications_user_id_created_at_id",
        "ix_publications_job_id",
        "ix_publications_status_created_at",
        "ix_publications_scheduled_at",
    },
    "publication_targets": {
        "ix_publication_targets_connected_account_id",
        "ix_publication_targets_platform",
        "ix_publication_targets_rendition_id",
        "ix_publication_targets_status_last_attempt_at",
        "ix_publication_targets_sweep_updated_at_id",
    },
}
PARTIAL_INDEXES = [
    ("ix_connected_accounts_platform_provider_user_id", "provider_user_id IS NOT NULL"),
    ("ix_connected_accounts_status_token_expires_at", "status = 'active'"),
    ("ix_publications_scheduled_at", "status = 'scheduled'"),
    ("ix_publication_targets_status_last_attempt_at", "'uploading'"),
    ("ix_publication_targets_status_last_attempt_at", "'unknown'"),
    ("ix_publication_targets_sweep_updated_at_id", "'pending'"),
    ("ix_publication_targets_sweep_updated_at_id", "'unknown'"),
]
EXPECTED_DELETE_ACTIONS = {
    "fk_connected_accounts_user_id_users": "CASCADE",
    "fk_connected_accounts_platform_platform_specs": "RESTRICT",
    "fk_account_credentials_connected_account_id_connected_accounts": "CASCADE",
    "fk_publications_user_id_users": "CASCADE",
    "fk_publications_job_id_jobs": "CASCADE",
    "fk_publication_targets_publication_id_publications": "CASCADE",
    "fk_publication_targets_connected_account_id_connected_accounts": "NO ACTION",
    "fk_publication_targets_platform_platform_specs": "RESTRICT",
    "fk_publication_targets_rendition_id_renditions": "NO ACTION",
    "fk_usage_records_publication_id_publications": "SET NULL",
}


@pytest.fixture
def connection(migrated_database_url: str) -> Iterator[Connection]:
    engine = create_engine(with_driver(migrated_database_url, PSYCOPG_SCHEME))
    with engine.connect() as opened:
        transaction = opened.begin()
        yield opened
        transaction.rollback()
    engine.dispose()


def insert_spec(connection: Connection, **overrides: Any) -> str:
    platform = str(overrides.get("platform", "youtube"))
    values: dict[str, Any] = {
        "platform": platform,
        "display_name": platform.title(),
        "kind": "oauth",
        "content_kind": "video",
        "aspects": ["16:9", "9:16"],
        "max_duration_ms": 120_000,
        "max_size_bytes": 1_000_000_000,
        "caption_max_chars": 5_000,
        "rate_limit_per_hour": 60,
    }
    connection.execute(sa.insert(metadata.tables["platform_specs"]).values(**{**values, **overrides}))
    return platform


def make_account(connection: Connection, user_id: UUID, platform: str = "youtube", **overrides: Any) -> UUID:
    values: dict[str, Any] = {"user_id": user_id, "platform": platform, "external_account_id": token()}
    return insert(connection, "connected_accounts", **{**values, **overrides})


def make_credentials(connection: Connection, account_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "connected_account_id": account_id,
        "ciphertext": b"c" * 40,
        "nonce": b"n" * 12,
        "key_version": 1,
    }
    return insert(connection, "account_credentials", **{**values, **overrides})


def make_publication(connection: Connection, user_id: UUID, job_id: UUID | None = None, **overrides: Any) -> UUID:
    values: dict[str, Any] = {"user_id": user_id, "job_id": job_id or make_job(connection, user_id)}
    return insert(connection, "publications", **{**values, **overrides})


def make_target(
    connection: Connection, publication_id: UUID, account_id: UUID, platform: str = "youtube", **overrides: Any
) -> UUID:
    values: dict[str, Any] = {
        "publication_id": publication_id,
        "connected_account_id": account_id,
        "platform": platform,
        "aspect": "9:16",
    }
    return insert(connection, "publication_targets", **{**values, **overrides})


@pytest.fixture
def world(connection: Connection) -> tuple[UUID, UUID, UUID]:
    insert_spec(connection)
    user_id = make_user(connection)
    return user_id, make_account(connection, user_id), make_publication(connection, user_id)


@pytest.mark.parametrize("table", PUBLISHING_TABLES)
def test_every_constraint_of_the_publishing_tables_exists_and_matches_the_models(
    connection: Connection, table: str
) -> None:
    names = constraint_names(connection, table)

    assert names >= DOCUMENTED_CONSTRAINTS[table]
    assert names == {str(item.name) for item in metadata.tables[table].constraints if item.name is not None}


@pytest.mark.parametrize("table", PUBLISHING_TABLES)
def test_every_index_of_the_publishing_tables_exists_with_its_documented_name(
    connection: Connection, table: str
) -> None:
    assert index_names(connection, table) == DOCUMENTED_INDEXES[table]


@pytest.mark.parametrize(("name", "predicate"), PARTIAL_INDEXES)
def test_partial_indexes_carry_their_predicates(connection: Connection, name: str, predicate: str) -> None:
    assert predicate in index_definition(connection, name)


def test_every_foreign_key_chooses_its_delete_action_explicitly(connection: Connection) -> None:
    actions = delete_actions(connection)

    assert {name: actions[name] for name in EXPECTED_DELETE_ACTIONS} == EXPECTED_DELETE_ACTIONS


@pytest.mark.parametrize("table", PUBLISHING_TABLES)
def test_the_models_agree_with_the_migrated_columns(connection: Connection, table: str) -> None:
    query = text(
        "SELECT column_name, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = :table"
    )
    migrated = {name: nullable == "YES" for name, nullable in connection.execute(query, {"table": table}).all()}
    modelled = {column.name: bool(column.nullable) for column in metadata.tables[table].columns}

    assert migrated == modelled


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"platform": "YouTube"}, "ck_platform_specs_platform_format"),
        ({"platform": "1x"}, "ck_platform_specs_platform_format"),
        ({"display_name": ""}, "ck_platform_specs_display_name"),
        ({"kind": "password"}, "ck_platform_specs_kind"),
        ({"content_kind": "audio"}, "ck_platform_specs_content_kind"),
        ({"aspects": []}, "ck_platform_specs_aspects_valid"),
        ({"aspects": ["4:3"]}, "ck_platform_specs_aspects_valid"),
        ({"max_duration_ms": 0}, "ck_platform_specs_limits_positive"),
        ({"max_size_bytes": 0}, "ck_platform_specs_limits_positive"),
        ({"caption_max_chars": 0}, "ck_platform_specs_limits_positive"),
        ({"rate_limit_per_hour": 0}, "ck_platform_specs_limits_positive"),
        ({"min_duration_ms": -1}, "ck_platform_specs_duration_range"),
        ({"min_duration_ms": 200_000}, "ck_platform_specs_duration_range"),
        ({"title_max_chars": 0}, "ck_platform_specs_optional_limits"),
        ({"hashtag_max": -1}, "ck_platform_specs_optional_limits"),
        ({"rate_limit_per_day": 0}, "ck_platform_specs_optional_limits"),
        ({"account_limit_per_day": 0}, "ck_platform_specs_optional_limits"),
        ({"counting_method": "words"}, "ck_platform_specs_counting_method"),
        ({"required_settings": ["a"] * 21}, "ck_platform_specs_required_settings_size"),
        ({"api_version": ""}, "ck_platform_specs_api_version_length"),
        ({"seed_revision": -1}, "ck_platform_specs_revisions"),
        ({"version": 0}, "ck_platform_specs_revisions"),
        ({"metadata": []}, "ck_platform_specs_metadata_object"),
    ],
)
def test_platform_spec_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        insert_spec(connection, **overrides)


def test_a_new_spec_is_disabled_and_has_empty_optional_columns(connection: Connection) -> None:
    insert_spec(connection, platform="devto", kind="api_key", content_kind="article")

    row = connection.execute(
        text(
            "SELECT is_enabled, counting_method, min_duration_ms, required_settings, seed_revision, version, "
            "metadata, title_max_chars FROM platform_specs WHERE platform = 'devto'"
        )
    ).one()

    assert tuple(row) == (False, "characters", 0, [], 0, 1, {}, None)


@pytest.mark.parametrize("counting_method", ["characters", "utf16", "graphemes", "bytes", "x_weighted"])
def test_every_counting_method_is_accepted(connection: Connection, counting_method: str) -> None:
    insert_spec(connection, counting_method=counting_method)


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"status": "paused"}, "ck_connected_accounts_status"),
        ({"external_account_id": ""}, "ck_connected_accounts_external_id_length"),
        ({"external_account_id": "x" * 256}, "ck_connected_accounts_external_id_length"),
        ({"provider_user_id": ""}, "ck_connected_accounts_provider_user_id_length"),
        ({"provider_user_id": "x" * 256}, "ck_connected_accounts_provider_user_id_length"),
        ({"account_type": "Page"}, "ck_connected_accounts_account_type_format"),
        ({"handle": "h" * 256}, "ck_connected_accounts_profile_length"),
        ({"avatar_url": "https://a.example/" + "p" * 2048}, "ck_connected_accounts_profile_length"),
        ({"scopes": ["s"] * 51}, "ck_connected_accounts_scopes_size"),
        ({"last_error": "e" * 501}, "ck_connected_accounts_last_error_length"),
        ({"refresh_failures": -1}, "ck_connected_accounts_refresh_failures"),
        ({"status": "disconnected"}, "ck_connected_accounts_disconnected_consistent"),
        ({"disconnected_at": NOW}, "ck_connected_accounts_disconnected_consistent"),
        ({"metadata": []}, "ck_connected_accounts_metadata_object"),
    ],
)
def test_connected_account_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    insert_spec(connection)
    with rejected(connection, constraint):
        make_account(connection, make_user(connection), **overrides)


@pytest.mark.parametrize("status", ["active", "expired", "revoked", "error"])
def test_live_account_statuses_are_accepted(connection: Connection, status: str) -> None:
    insert_spec(connection)

    make_account(connection, make_user(connection), status=status)


def test_a_disconnected_account_needs_its_disconnection_time(connection: Connection) -> None:
    insert_spec(connection)

    make_account(connection, make_user(connection), status="disconnected", disconnected_at=NOW)


def test_a_new_account_is_active_with_empty_scopes_and_metadata(connection: Connection) -> None:
    insert_spec(connection)
    account_id = make_account(connection, make_user(connection))

    row = connection.execute(
        text("SELECT status, scopes, metadata, refresh_failures FROM connected_accounts WHERE id = :id"),
        {"id": account_id},
    ).one()

    assert tuple(row) == ("active", [], {}, 0)


def test_an_account_is_unique_per_user_platform_and_external_id_and_reconnect_reuses_the_row(
    connection: Connection,
) -> None:
    insert_spec(connection)
    insert_spec(connection, platform="blogger")
    user_id = make_user(connection)
    make_account(connection, user_id, external_account_id="channel-1")

    with rejected(connection, "uq_connected_accounts_user_id_platform_external_account_id"):
        make_account(connection, user_id, external_account_id="channel-1")
    make_account(connection, user_id, "blogger", external_account_id="channel-1")
    make_account(connection, make_user(connection), external_account_id="channel-1")


def test_an_account_needs_a_known_platform_and_a_platform_with_accounts_cannot_be_deleted(
    connection: Connection,
) -> None:
    user_id = make_user(connection)
    with rejected(connection, "fk_connected_accounts_platform_platform_specs"):
        make_account(connection, user_id, "unknown")
    insert_spec(connection)
    make_account(connection, user_id)

    with rejected(connection, "fk_connected_accounts_platform_platform_specs"):
        connection.execute(text("DELETE FROM platform_specs WHERE platform = 'youtube'"))


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"nonce": b"n" * 11}, "ck_account_credentials_nonce_length"),
        ({"nonce": b"n" * 13}, "ck_account_credentials_nonce_length"),
        ({"ciphertext": b"c" * 16}, "ck_account_credentials_ciphertext_length"),
        ({"key_version": 0}, "ck_account_credentials_key_version_positive"),
    ],
)
def test_credential_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    insert_spec(connection)
    account_id = make_account(connection, make_user(connection))

    with rejected(connection, constraint):
        make_credentials(connection, account_id, **overrides)


def test_an_account_has_at_most_one_credential_row_and_it_goes_with_the_account(connection: Connection) -> None:
    insert_spec(connection)
    account_id = make_account(connection, make_user(connection))
    make_credentials(connection, account_id)

    with rejected(connection, "pk_account_credentials"):
        make_credentials(connection, account_id)
    connection.execute(text("DELETE FROM connected_accounts WHERE id = :id"), {"id": account_id})

    assert count(connection, "account_credentials", account_id) == 0


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"status": "sent"}, "ck_publications_status"),
        ({"status": "scheduled"}, "ck_publications_scheduled_has_time"),
        ({"master_caption": "c" * 5_001}, "ck_publications_master_caption_length"),
        ({"timezone": ""}, "ck_publications_timezone_length"),
        ({"status": "completed"}, "ck_publications_completed_consistent"),
        ({"completed_at": NOW}, "ck_publications_completed_consistent"),
        ({"status": "cancelled"}, "ck_publications_cancelled_consistent"),
        ({"cancelled_at": NOW}, "ck_publications_cancelled_consistent"),
    ],
)
def test_publication_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_publication(connection, make_user(connection), **overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "draft"},
        {"status": "scheduled", "scheduled_at": NOW + timedelta(days=1), "timezone": "Asia/Kolkata"},
        {"status": "publishing", "started_at": NOW},
        {"status": "completed", "completed_at": NOW},
        {"status": "partially_failed", "completed_at": NOW},
        {"status": "failed", "completed_at": NOW},
        {"status": "cancelled", "cancelled_at": NOW},
    ],
)
def test_every_documented_publication_state_is_accepted(connection: Connection, overrides: dict[str, Any]) -> None:
    make_publication(connection, make_user(connection), **overrides)


def test_a_new_publication_is_a_draft_in_utc(connection: Connection) -> None:
    publication_id = make_publication(connection, make_user(connection))

    row = connection.execute(
        text("SELECT status, timezone, scheduled_at FROM publications WHERE id = :id"), {"id": publication_id}
    ).one()

    assert tuple(row) == ("draft", "UTC", None)


def test_deleting_the_job_or_the_user_removes_the_publication(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)
    by_job = make_publication(connection, user_id, job_id)
    other_job = make_job(connection, user_id)
    by_user = make_publication(connection, user_id, other_job)

    connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_id})
    assert count(connection, "publications", by_job) == 0
    delete_user(connection, user_id)

    assert count(connection, "publications", by_user) == 0


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"status": "queued"}, "ck_publication_targets_status"),
        ({"status": "published"}, "ck_publication_targets_published_consistent"),
        ({"published_at": NOW}, "ck_publication_targets_published_consistent"),
        ({"attempts": -1}, "ck_publication_targets_attempts_non_negative"),
        ({"reconcile_attempts": -1}, "ck_publication_targets_attempts_non_negative"),
        ({"settings": []}, "ck_publication_targets_settings_object"),
        ({"state": []}, "ck_publication_targets_state_object"),
        ({"article": []}, "ck_publication_targets_article_object"),
        ({"aspect": "4:3"}, "ck_publication_targets_aspect"),
        ({"error_class": "boom"}, "ck_publication_targets_error_class"),
        ({"resolution": "guess"}, "ck_publication_targets_resolution"),
        ({"title": "t" * 301}, "ck_publication_targets_text_length"),
        ({"caption": "c" * 20_001}, "ck_publication_targets_text_length"),
        ({"external_post_id": "p" * 256}, "ck_publication_targets_external_length"),
        ({"external_url": "https://a.example/" + "p" * 2048}, "ck_publication_targets_external_length"),
        ({"last_error": "e" * 2_001}, "ck_publication_targets_last_error_length"),
        ({"last_error_code": "Not A Code"}, "ck_publication_targets_last_error_code_format"),
        ({"hashtags": ["h"] * 101}, "ck_publication_targets_hashtags_size"),
        ({"depends_on": [uuid4() for _ in range(13)]}, "ck_publication_targets_depends_on_size"),
        ({"credits_reserved": -1}, "ck_publication_targets_credits_range"),
        ({"credits_charged": 1}, "ck_publication_targets_credits_range"),
        ({"status": "unknown"}, "ck_publication_targets_unknown_has_time"),
        ({"ai_disclosure_required": True}, "ck_publication_targets_ai_disclosure_required_applied"),
        ({"ai_disclosure_applied": True}, "ck_publication_targets_ai_disclosure_method_consistent"),
        ({"ai_disclosure_method": "caption_line"}, "ck_publication_targets_ai_disclosure_method_consistent"),
        (
            {"ai_disclosure_applied": True, "ai_disclosure_method": "sticker"},
            "ck_publication_targets_ai_disclosure_method",
        ),
    ],
)
def test_publication_target_value_checks(
    connection: Connection, world: tuple[UUID, UUID, UUID], overrides: dict[str, Any], constraint: str
) -> None:
    _, account_id, publication_id = world

    with rejected(connection, constraint):
        make_target(connection, publication_id, account_id, **overrides)


def test_a_required_disclosure_cannot_be_removed_from_a_target(
    connection: Connection, world: tuple[UUID, UUID, UUID]
) -> None:
    _, account_id, publication_id = world
    target_id = make_target(
        connection,
        publication_id,
        account_id,
        ai_disclosure_required=True,
        ai_disclosure_applied=True,
        ai_disclosure_method="platform_field",
    )

    with rejected(connection, "ck_publication_targets_ai_disclosure_required_applied"):
        update(connection, "publication_targets", target_id, ai_disclosure_applied=False, ai_disclosure_method=None)
    assert column_value(connection, "publication_targets", target_id, "ai_disclosure_method") == "platform_field"


def test_a_target_cannot_depend_on_itself(connection: Connection, world: tuple[UUID, UUID, UUID]) -> None:
    _, account_id, publication_id = world
    target_id = uuid4()

    with rejected(connection, "ck_publication_targets_depends_not_self"):
        make_target(connection, publication_id, account_id, id=target_id, depends_on=[target_id])


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "pending"},
        {"status": "uploading", "attempts": 1, "last_attempt_at": NOW},
        {"status": "publishing", "attempts": 1, "last_attempt_at": NOW},
        {"status": "published", "published_at": NOW, "external_post_id": "p1", "external_url": "https://x.example/p1"},
        {"status": "unknown", "unknown_since": NOW, "reconcile_attempts": 1, "error_class": "transient"},
        {"status": "failed", "last_error": "No.", "last_error_code": "platform_rejected", "error_class": "rejected"},
        {"status": "cancelled"},
        {"credits_reserved": 5, "credits_charged": 3, "reservation_id": uuid4()},
        {"state": {"upload": {"session": "abc"}}, "depends_on": [uuid4()], "article": {"markdown": "# Hi"}},
    ],
)
def test_every_documented_target_state_is_accepted(
    connection: Connection, world: tuple[UUID, UUID, UUID], overrides: dict[str, Any]
) -> None:
    _, account_id, publication_id = world

    make_target(connection, publication_id, account_id, **overrides)


def test_a_new_target_is_pending_with_empty_checkpoints_and_no_credits(
    connection: Connection, world: tuple[UUID, UUID, UUID]
) -> None:
    _, account_id, publication_id = world
    target_id = make_target(connection, publication_id, account_id)

    row = connection.execute(
        text(
            "SELECT status, state, settings, hashtags, depends_on, attempts, reconcile_attempts, "
            "credits_reserved, credits_charged, rendition_id FROM publication_targets WHERE id = :id"
        ),
        {"id": target_id},
    ).one()

    assert tuple(row) == ("pending", {}, {}, [], [], 0, 0, 0, 0, None)


def test_an_account_is_targeted_once_per_publication(connection: Connection, world: tuple[UUID, UUID, UUID]) -> None:
    _, account_id, publication_id = world
    make_target(connection, publication_id, account_id)

    with rejected(connection, "uq_publication_targets_publication_id_connected_account_id"):
        make_target(connection, publication_id, account_id)


def test_a_target_uses_the_accounts_platform_from_the_spec_table(
    connection: Connection, world: tuple[UUID, UUID, UUID]
) -> None:
    _, account_id, publication_id = world

    with rejected(connection, "fk_publication_targets_platform_platform_specs"):
        make_target(connection, publication_id, account_id, "unknown")


def test_an_account_with_history_cannot_be_deleted_on_its_own_but_goes_with_its_user(
    connection: Connection, world: tuple[UUID, UUID, UUID]
) -> None:
    user_id, account_id, publication_id = world
    target_id = make_target(connection, publication_id, account_id)

    with rejected(connection, "fk_publication_targets_connected_account_id_connected_accounts"):
        connection.execute(text("DELETE FROM connected_accounts WHERE id = :id"), {"id": account_id})
        connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    delete_user(connection, user_id)
    connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

    assert count(connection, "publication_targets", target_id) == 0
    assert count(connection, "connected_accounts", account_id) == 0


def test_a_user_whose_target_uses_a_rendition_is_deleted_with_every_row_that_references_the_other(
    connection: Connection, world: tuple[UUID, UUID, UUID]
) -> None:
    user_id, account_id, publication_id = world
    rendition_id = make_rendition(connection, make_render(connection, user_id), aspect="9:16", width=1080, height=1920)
    target_id = make_target(connection, publication_id, account_id, rendition_id=rendition_id)

    delete_user(connection, user_id)
    connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

    assert count(connection, "publication_targets", target_id) == 0
    assert count(connection, "renditions", rendition_id) == 0


def test_deleting_a_publication_removes_its_targets(connection: Connection, world: tuple[UUID, UUID, UUID]) -> None:
    _, account_id, publication_id = world
    target_id = make_target(connection, publication_id, account_id)

    connection.execute(text("DELETE FROM publications WHERE id = :id"), {"id": publication_id})

    assert count(connection, "publication_targets", target_id) == 0


def test_a_rendition_in_use_cannot_be_deleted_and_a_target_may_wait_for_one(
    connection: Connection, world: tuple[UUID, UUID, UUID]
) -> None:
    user_id, account_id, publication_id = world
    rendition_id = make_rendition(connection, make_render(connection, user_id), aspect="9:16", width=1080, height=1920)
    waiting = make_target(connection, publication_id, account_id)
    other_account = make_account(connection, user_id)
    rendered = make_target(connection, publication_id, other_account, rendition_id=rendition_id)

    with rejected(connection, "fk_publication_targets_rendition_id_renditions"):
        connection.execute(text("DELETE FROM renditions WHERE id = :id"), {"id": rendition_id})
        connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))

    assert count(connection, "publication_targets", waiting) == 1
    assert count(connection, "publication_targets", rendered) == 1


def test_usage_records_keep_their_row_when_the_publication_goes(
    connection: Connection, world: tuple[UUID, UUID, UUID]
) -> None:
    user_id, _, publication_id = world
    usage_id = insert(
        connection,
        "usage_records",
        user_id=user_id,
        publication_id=publication_id,
        stage="publish",
        provider="internal",
        idempotency_key=f"usage:{token()}",
    )

    connection.execute(text("DELETE FROM publications WHERE id = :id"), {"id": publication_id})

    row = connection.execute(
        text("SELECT publication_id FROM usage_records WHERE id = :id"), {"id": usage_id}
    ).scalar_one()
    assert row is None


def test_a_usage_record_cannot_point_at_a_missing_publication(connection: Connection) -> None:
    user_id = make_user(connection)

    with rejected(connection, "fk_usage_records_publication_id_publications"):
        insert(
            connection,
            "usage_records",
            user_id=user_id,
            publication_id=uuid4(),
            stage="publish",
            provider="internal",
            idempotency_key=f"usage:{token()}",
        )


def test_the_publishing_permissions_exist_and_only_reading_goes_to_the_admin_role(connection: Connection) -> None:
    keys = set(connection.execute(text("SELECT key FROM permissions WHERE key LIKE 'publishing.%'")).scalars())
    query = text(
        "SELECT permissions.key FROM role_permissions "
        "JOIN roles ON roles.id = role_permissions.role_id "
        "JOIN permissions ON permissions.id = role_permissions.permission_id "
        "WHERE roles.key = :role AND permissions.key LIKE 'publishing.%'"
    )

    assert keys == {"publishing.read_all", "publishing.specs.manage"}
    assert set(connection.execute(query, {"role": "admin"}).scalars()) == {"publishing.read_all"}
    assert set(connection.execute(query, {"role": "user"}).scalars()) == set()
