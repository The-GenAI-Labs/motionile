from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Connection, create_engine, text
from tests.integration.test_generation_schema import make_job, make_share_link, make_skill_version, make_system_skill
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
    make_cloned_voice,
    make_render,
    make_rendition,
    make_user,
    rejected,
    token,
    update,
)

from motionile.core.config import PSYCOPG_SCHEME, with_driver
from motionile.core.ids import new_id
from motionile.models import metadata
from motionile.modules.access import PERMISSION_KEYS
from motionile.modules.integrations import INTEGRATION_SCOPES

NOW = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
LAUNCH_TABLES = (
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
LAUNCH_PERMISSION_KEYS = {"moderation.manage", "support.read", "integrations.manage"}
DOCUMENTED_INDEXES = {
    "api_keys": {"ix_api_keys_user_id_created_at", "ix_api_keys_expires_at", "ix_api_keys_revoked_at"},
    "mcp_clients": {
        "ix_mcp_clients_created_at",
        "ix_mcp_clients_blocked_by",
        "ix_mcp_clients_created_by",
        "ix_mcp_clients_registration_type_last_used_at",
    },
    "mcp_grants": {
        "ix_mcp_grants_user_id_client_id",
        "ix_mcp_grants_user_id_created_at",
        "ix_mcp_grants_client_id",
        "ix_mcp_grants_expires_at",
        "ix_mcp_grants_revoked_at",
    },
    "mcp_refresh_tokens": {
        "ix_mcp_refresh_tokens_grant_id",
        "ix_mcp_refresh_tokens_parent_id",
        "ix_mcp_refresh_tokens_absolute_expires_at",
    },
    "integration_usage": {
        "ix_integration_usage_mcp_grant_id_created_at",
        "ix_integration_usage_api_key_id_created_at",
        "ix_integration_usage_user_id",
        "ix_integration_usage_created_at",
    },
    "content_reports": {
        "ix_content_reports_status_created_at",
        "ix_content_reports_subject_user_id_created_at",
        "ix_content_reports_share_link_id",
        "ix_content_reports_job_id",
        "ix_content_reports_voice_id",
        "ix_content_reports_reporter_id",
        "ix_content_reports_handled_by",
        "ix_content_reports_handled_at",
    },
    "email_suppressions": {"ix_email_suppressions_created_at", "ix_email_suppressions_created_by"},
    "contact_messages": {
        "ix_contact_messages_status_created_at",
        "ix_contact_messages_created_at",
        "ix_contact_messages_user_id",
        "ix_contact_messages_handled_by",
    },
    "user_consents": {"ix_user_consents_user_id_document_accepted_at"},
}
PARTIAL_INDEXES = [
    ("ix_api_keys_expires_at", "expires_at IS NOT NULL"),
    ("ix_api_keys_revoked_at", "revoked_at IS NOT NULL"),
    ("ix_mcp_grants_user_id_client_id", "revoked_at IS NULL"),
    ("ix_mcp_grants_revoked_at", "revoked_at IS NOT NULL"),
    ("ix_content_reports_handled_at", "handled_at IS NOT NULL"),
]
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
    "fk_skill_versions_public_summary_reviewed_by_users": "SET NULL",
    "fk_share_links_blocked_by_users": "SET NULL",
}
RESOURCE = "https://mcp.motionile.test/mcp"
CONFIDENTIAL_CLIENT_METHOD = "client_secret_basic"


@pytest.fixture
def connection(migrated_database_url: str) -> Iterator[Connection]:
    engine = create_engine(with_driver(migrated_database_url, PSYCOPG_SCHEME))
    with engine.connect() as opened:
        transaction = opened.begin()
        yield opened
        transaction.rollback()
    engine.dispose()


def make_api_key(connection: Connection, user_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "user_id": user_id,
        "name": "Automation",
        "prefix": f"mtl_{token()[:8]}",
        "key_hash": digest(),
        "scopes": ["videos:read", "credits:read"],
    }
    return insert(connection, "api_keys", **{**values, **overrides})


def make_client(connection: Connection, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "client_id": f"mcp_{token()}",
        "registration_type": "dynamic",
        "name": "Claude",
        "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
    }
    return insert(connection, "mcp_clients", **{**values, **overrides})


def make_grant(connection: Connection, user_id: UUID, client_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "user_id": user_id,
        "client_id": client_id,
        "scopes": ["catalog:read", "videos:create"],
        "resource": RESOURCE,
        "daily_credit_limit": 200,
        "expires_at": NOW + timedelta(days=90),
    }
    return insert(connection, "mcp_grants", **{**values, **overrides})


def make_refresh_token(connection: Connection, grant_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "grant_id": grant_id,
        "token_hash": digest(),
        "idle_expires_at": NOW + timedelta(days=30),
        "absolute_expires_at": NOW + timedelta(days=90),
    }
    return insert(connection, "mcp_refresh_tokens", **{**values, **overrides})


def make_usage(connection: Connection, user_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "user_id": user_id,
        "tool": "create_video",
        "reference_type": "job",
        "reference_id": new_id(),
        "credits": 80,
    }
    return insert(connection, "integration_usage", **{**values, **overrides})


def make_report(connection: Connection, subject_user_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "subject_type": "account",
        "subject_user_id": subject_user_id,
        "source": "user",
        "reason": "spam_or_scam",
    }
    return insert(connection, "content_reports", **{**values, **overrides})


def make_shared_video(connection: Connection, user_id: UUID) -> tuple[UUID, UUID]:
    job_id = make_job(connection, user_id)
    rendition_id = make_rendition(connection, make_render(connection, user_id))
    return job_id, make_share_link(connection, job_id, rendition_id)


def make_suppression(connection: Connection, **overrides: Any) -> UUID:
    values: dict[str, Any] = {"email": f"{token()[:12]}@example.com", "reason": "bounce"}
    return insert(connection, "email_suppressions", **{**values, **overrides})


def make_message(connection: Connection, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "name": "Asha",
        "email": "asha@example.com",
        "subject": "Billing question",
        "body": "How do credits expire?",
    }
    return insert(connection, "contact_messages", **{**values, **overrides})


def make_consent(connection: Connection, user_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "user_id": user_id,
        "document": "terms",
        "version": "2026-11-04",
        "accepted_at": NOW,
        "context": "registration",
    }
    return insert(connection, "user_consents", **{**values, **overrides})


@pytest.mark.parametrize("table", LAUNCH_TABLES)
def test_every_constraint_of_the_launch_tables_exists_and_matches_the_models(
    connection: Connection, table: str
) -> None:
    names = constraint_names(connection, table)

    assert f"pk_{table}" in names
    assert names == {str(item.name) for item in metadata.tables[table].constraints if item.name is not None}


@pytest.mark.parametrize("table", LAUNCH_TABLES)
def test_every_index_of_the_launch_tables_exists_with_its_documented_name(connection: Connection, table: str) -> None:
    assert index_names(connection, table) == DOCUMENTED_INDEXES[table]


@pytest.mark.parametrize(("name", "predicate"), PARTIAL_INDEXES)
def test_partial_indexes_carry_their_predicates(connection: Connection, name: str, predicate: str) -> None:
    assert predicate in index_definition(connection, name)


def test_the_live_grant_index_is_unique(connection: Connection) -> None:
    assert "CREATE UNIQUE INDEX" in index_definition(connection, "ix_mcp_grants_user_id_client_id")


def test_every_foreign_key_chooses_its_delete_action_explicitly(connection: Connection) -> None:
    actions = delete_actions(connection)

    assert {name: actions[name] for name in EXPECTED_DELETE_ACTIONS} == EXPECTED_DELETE_ACTIONS


@pytest.mark.parametrize("table", [*LAUNCH_TABLES, "skill_versions", "share_links", "audit_log"])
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
        ({"name": ""}, "ck_api_keys_name_length"),
        ({"name": "n" * 65}, "ck_api_keys_name_length"),
        ({"prefix": "mo_live_3f9a2c"}, "ck_api_keys_prefix_format"),
        ({"prefix": "mtl_ABCDEFGH"}, "ck_api_keys_prefix_format"),
        ({"prefix": "mtl_abc"}, "ck_api_keys_prefix_format"),
        ({"key_hash": b"short"}, "ck_api_keys_key_hash_length"),
        ({"scopes": []}, "ck_api_keys_scopes_not_empty"),
        ({"scopes": ["videos:read", "admin:all"]}, "ck_api_keys_scopes_valid"),
        ({"daily_credit_limit": -1}, "ck_api_keys_daily_credit_limit_non_negative"),
    ],
)
def test_api_key_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_api_key(connection, make_user(connection), **overrides)


def test_an_api_key_accepts_every_scope_and_an_optional_limit(connection: Connection) -> None:
    key_id = make_api_key(connection, make_user(connection), scopes=list(INTEGRATION_SCOPES), daily_credit_limit=0)

    assert column_value(connection, "api_keys", key_id, "scopes") == list(INTEGRATION_SCOPES)
    assert column_value(connection, "api_keys", key_id, "daily_credit_limit") == 0


def test_api_key_prefixes_and_hashes_are_unique(connection: Connection) -> None:
    user_id = make_user(connection)
    key_hash = digest()
    make_api_key(connection, user_id, prefix="mtl_abcd1234", key_hash=key_hash)

    with rejected(connection, "uq_api_keys_prefix"):
        make_api_key(connection, user_id, prefix="mtl_abcd1234")
    with rejected(connection, "uq_api_keys_key_hash"):
        make_api_key(connection, user_id, key_hash=key_hash)


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"client_id": ""}, "ck_mcp_clients_client_id_length"),
        ({"client_id": "c" * 2049}, "ck_mcp_clients_client_id_length"),
        ({"registration_type": "implicit"}, "ck_mcp_clients_registration_type"),
        (
            {"registration_type": "metadata_document", "client_id": "http://app.example/client.json"},
            "ck_mcp_clients_metadata_document_url",
        ),
        (
            {"registration_type": "metadata_document", "client_id": "https://app.example"},
            "ck_mcp_clients_metadata_document_url",
        ),
        (
            {"registration_type": "metadata_document", "client_id": "https://app.example/client.json#a"},
            "ck_mcp_clients_metadata_document_url",
        ),
        ({"name": ""}, "ck_mcp_clients_name_length"),
        ({"name": "n" * 201}, "ck_mcp_clients_name_length"),
        ({"client_uri": "https://a.example/" + "p" * 2048}, "ck_mcp_clients_uri_length"),
        ({"logo_uri": ""}, "ck_mcp_clients_uri_length"),
        ({"redirect_uris": []}, "ck_mcp_clients_redirect_uris_size"),
        ({"redirect_uris": [f"https://a.example/{index}" for index in range(21)]}, "ck_mcp_clients_redirect_uris_size"),
        ({"grant_types": []}, "ck_mcp_clients_grant_types_valid"),
        ({"grant_types": ["authorization_code", "implicit"]}, "ck_mcp_clients_grant_types_valid"),
        (
            {"token_endpoint_auth_method": "private_key_jwt", "client_secret_hash": digest()},
            "ck_mcp_clients_token_endpoint_auth_method",
        ),
        ({"client_secret_hash": digest()}, "ck_mcp_clients_secret_matches_type"),
        ({"token_endpoint_auth_method": "client_secret_post"}, "ck_mcp_clients_secret_matches_type"),
        (
            {"token_endpoint_auth_method": "client_secret_basic", "client_secret_hash": b"short"},
            "ck_mcp_clients_client_secret_hash_length",
        ),
        ({"software_id": ""}, "ck_mcp_clients_software_length"),
        ({"software_version": "v" * 65}, "ck_mcp_clients_software_length"),
        ({"metadata": []}, "ck_mcp_clients_metadata_object"),
        ({"metadata_expires_at": NOW}, "ck_mcp_clients_metadata_cache_consistent"),
        (
            {"metadata_fetched_at": NOW, "metadata_expires_at": NOW - timedelta(seconds=1)},
            "ck_mcp_clients_metadata_cache_consistent",
        ),
        ({"blocked_at": NOW}, "ck_mcp_clients_block_consistent"),
        ({"block_reason": "Abuse"}, "ck_mcp_clients_block_consistent"),
        ({"blocked_at": NOW, "block_reason": ""}, "ck_mcp_clients_block_reason_length"),
        ({"blocked_at": NOW, "block_reason": "r" * 501}, "ck_mcp_clients_block_reason_length"),
    ],
)
def test_mcp_client_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_client(connection, **overrides)


def test_a_new_client_is_public_unverified_and_may_use_codes_and_refresh_tokens(connection: Connection) -> None:
    client_id = make_client(connection)

    row = connection.execute(
        text(
            "SELECT grant_types, token_endpoint_auth_method, is_verified, metadata, blocked_at "
            "FROM mcp_clients WHERE id = :id"
        ),
        {"id": client_id},
    ).one()

    assert tuple(row) == (["authorization_code", "refresh_token"], "none", False, {}, None)


def test_metadata_document_and_confidential_clients_are_accepted(connection: Connection) -> None:
    make_client(
        connection,
        registration_type="metadata_document",
        client_id="https://app.example.com/oauth/client-metadata.json",
        metadata={"client_id": "https://app.example.com/oauth/client-metadata.json"},
        metadata_fetched_at=NOW,
        metadata_expires_at=NOW + timedelta(hours=1),
    )
    make_client(
        connection,
        registration_type="manual",
        token_endpoint_auth_method=CONFIDENTIAL_CLIENT_METHOD,
        client_secret_hash=digest(),
        created_by=make_user(connection),
    )


def test_client_ids_are_unique(connection: Connection) -> None:
    make_client(connection, client_id="mcp_fixed")

    with rejected(connection, "uq_mcp_clients_client_id"):
        make_client(connection, client_id="mcp_fixed")


def test_deleting_the_blocking_admin_keeps_the_block(connection: Connection) -> None:
    admin_id = make_user(connection)
    client_id = make_client(connection, blocked_at=NOW, blocked_by=admin_id, block_reason="Phishing redirects")

    delete_user(connection, admin_id)

    assert column_value(connection, "mcp_clients", client_id, "blocked_by") is None
    assert column_value(connection, "mcp_clients", client_id, "blocked_at") == NOW


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"scopes": []}, "ck_mcp_grants_scopes_not_empty"),
        ({"scopes": ["catalog:read", "users:read"]}, "ck_mcp_grants_scopes_valid"),
        ({"resource": ""}, "ck_mcp_grants_resource_format"),
        ({"resource": "ftp://mcp.motionile.test/mcp"}, "ck_mcp_grants_resource_format"),
        ({"resource": "https://mcp.motionile.test/mcp#tools"}, "ck_mcp_grants_resource_format"),
        ({"resource": "https://mcp.motionile.test/" + "p" * 2048}, "ck_mcp_grants_resource_format"),
        ({"daily_credit_limit": -1}, "ck_mcp_grants_daily_credit_limit_non_negative"),
        ({"revoked_at": NOW, "revoke_reason": "expired"}, "ck_mcp_grants_revoke_reason"),
        ({"revoked_at": NOW}, "ck_mcp_grants_revocation_consistent"),
        ({"revoke_reason": "user"}, "ck_mcp_grants_revocation_consistent"),
    ],
)
def test_mcp_grant_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_grant(connection, make_user(connection), make_client(connection), **overrides)


@pytest.mark.parametrize(
    "reason", ["user", "admin", "client", "reuse_detected", "client_blocked", "user_suspended", "user_deleted"]
)
def test_every_revoke_reason_is_accepted(connection: Connection, reason: str) -> None:
    make_grant(connection, make_user(connection), make_client(connection), revoked_at=NOW, revoke_reason=reason)


def test_a_user_has_one_live_grant_per_client_and_revoked_grants_do_not_count(connection: Connection) -> None:
    user_id = make_user(connection)
    client_id = make_client(connection)
    first = make_grant(connection, user_id, client_id)

    with rejected(connection, "ix_mcp_grants_user_id_client_id"):
        make_grant(connection, user_id, client_id)
    update(connection, "mcp_grants", first, revoked_at=NOW, revoke_reason="user")
    make_grant(connection, user_id, client_id)
    make_grant(connection, make_user(connection), client_id)


def test_deleting_a_client_removes_its_grants_tokens_and_usage(connection: Connection) -> None:
    user_id = make_user(connection)
    client_id = make_client(connection)
    grant_id = make_grant(connection, user_id, client_id)
    token_id = make_refresh_token(connection, grant_id)
    usage_id = make_usage(connection, user_id, mcp_grant_id=grant_id)

    connection.execute(text("DELETE FROM mcp_clients WHERE id = :id"), {"id": client_id})

    assert count(connection, "mcp_grants", grant_id) == 0
    assert count(connection, "mcp_refresh_tokens", token_id) == 0
    assert count(connection, "integration_usage", usage_id) == 0


def test_deleting_a_user_removes_every_integration_row(connection: Connection) -> None:
    user_id = make_user(connection)
    client_id = make_client(connection)
    grant_id = make_grant(connection, user_id, client_id)
    token_id = make_refresh_token(connection, grant_id)
    key_id = make_api_key(connection, user_id)
    grant_usage = make_usage(connection, user_id, mcp_grant_id=grant_id)
    key_usage = make_usage(connection, user_id, api_key_id=key_id)

    delete_user(connection, user_id)

    assert count(connection, "mcp_clients", client_id) == 1
    for table, key in (
        ("mcp_grants", grant_id),
        ("mcp_refresh_tokens", token_id),
        ("api_keys", key_id),
        ("integration_usage", grant_usage),
        ("integration_usage", key_usage),
    ):
        assert count(connection, table, key) == 0, table


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"token_hash": b"short"}, "ck_mcp_refresh_tokens_token_hash_length"),
        ({"idle_expires_at": NOW + timedelta(days=91)}, "ck_mcp_refresh_tokens_expiry_order"),
    ],
)
def test_refresh_token_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    grant_id = make_grant(connection, make_user(connection), make_client(connection))

    with rejected(connection, constraint):
        make_refresh_token(connection, grant_id, **overrides)


def test_a_refresh_token_cannot_be_its_own_parent_and_hashes_are_unique(connection: Connection) -> None:
    grant_id = make_grant(connection, make_user(connection), make_client(connection))
    token_hash = digest()
    make_refresh_token(connection, grant_id, token_hash=token_hash)
    own = new_id()

    with rejected(connection, "ck_mcp_refresh_tokens_not_own_parent"):
        make_refresh_token(connection, grant_id, id=own, parent_id=own)
    with rejected(connection, "uq_mcp_refresh_tokens_token_hash"):
        make_refresh_token(connection, grant_id, token_hash=token_hash)


def test_a_rotation_chain_survives_the_purge_of_its_first_token(connection: Connection) -> None:
    grant_id = make_grant(connection, make_user(connection), make_client(connection))
    parent = make_refresh_token(connection, grant_id, rotated_at=NOW)
    child = make_refresh_token(connection, grant_id, parent_id=parent)

    connection.execute(text("DELETE FROM mcp_refresh_tokens WHERE id = :id"), {"id": parent})

    assert column_value(connection, "mcp_refresh_tokens", child, "parent_id") is None


@pytest.mark.parametrize("principal", ["neither", "both"])
def test_integration_usage_belongs_to_exactly_one_grant_or_key(connection: Connection, principal: str) -> None:
    user_id = make_user(connection)
    owners: dict[str, Any] = {}
    if principal == "both":
        owners = {
            "mcp_grant_id": make_grant(connection, user_id, make_client(connection)),
            "api_key_id": make_api_key(connection, user_id),
        }

    with rejected(connection, "ck_integration_usage_principal"):
        make_usage(connection, user_id, **owners)


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"tool": "CreateVideo"}, "ck_integration_usage_tool_format"),
        ({"tool": ""}, "ck_integration_usage_tool_format"),
        ({"reference_type": "render"}, "ck_integration_usage_reference_type"),
        ({"status": "pending"}, "ck_integration_usage_status"),
        ({"credits": -1}, "ck_integration_usage_credits_range"),
        ({"status": "committed", "charged": 81}, "ck_integration_usage_credits_range"),
        ({"status": "committed", "charged": -1}, "ck_integration_usage_credits_range"),
        ({"status": "committed"}, "ck_integration_usage_charged_consistent"),
        ({"charged": 10}, "ck_integration_usage_charged_consistent"),
        ({"status": "released", "charged": 0}, "ck_integration_usage_charged_consistent"),
    ],
)
def test_integration_usage_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    user_id = make_user(connection)
    grant_id = make_grant(connection, user_id, make_client(connection))

    with rejected(connection, constraint):
        make_usage(connection, user_id, mcp_grant_id=grant_id, **overrides)


def test_usage_is_unique_per_reference_and_starts_reserved(connection: Connection) -> None:
    user_id = make_user(connection)
    key_id = make_api_key(connection, user_id)
    reference_id = new_id()
    usage_id = make_usage(connection, user_id, api_key_id=key_id, reference_id=reference_id)
    make_usage(connection, user_id, api_key_id=key_id, reference_type="publication", reference_id=reference_id)

    with rejected(connection, "uq_integration_usage_reference_type_reference_id"):
        make_usage(connection, user_id, api_key_id=key_id, reference_id=reference_id)
    assert column_value(connection, "integration_usage", usage_id, "status") == "reserved"
    update(connection, "integration_usage", usage_id, status="committed", charged=80)


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"subject_type": "comment"}, "ck_content_reports_subject_type"),
        ({"source": "admin"}, "ck_content_reports_source"),
        ({"reason": "boring"}, "ck_content_reports_reason"),
        ({"reason": "job_velocity"}, "ck_content_reports_source_consistent"),
        ({"source": "system"}, "ck_content_reports_source_consistent"),
        (
            {"source": "system", "reason": "job_velocity", "reporter_email": "a@example.com"},
            "ck_content_reports_source_consistent",
        ),
        ({"details": ""}, "ck_content_reports_details_length"),
        ({"details": "d" * 2001}, "ck_content_reports_details_length"),
        ({"reporter_email": "not-an-email"}, "ck_content_reports_reporter_email_format"),
        ({"reporter_email": "a" * 310 + "@example.com"}, "ck_content_reports_reporter_email_format"),
        ({"status": "closed", "handled_at": NOW}, "ck_content_reports_status"),
        ({"status": "actioned", "handled_at": NOW, "action": "deleted"}, "ck_content_reports_action"),
        ({"status": "actioned", "handled_at": NOW}, "ck_content_reports_action_consistent"),
        (
            {"status": "dismissed", "handled_at": NOW, "action": "owner_suspended"},
            "ck_content_reports_action_consistent",
        ),
        ({"status": "dismissed"}, "ck_content_reports_handled_consistent"),
        ({"handled_at": NOW}, "ck_content_reports_handled_consistent"),
        ({"resolution": ""}, "ck_content_reports_resolution_length"),
    ],
)
def test_content_report_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_report(connection, make_user(connection), **overrides)


def test_report_subject_columns_match_the_subject_type(connection: Connection) -> None:
    owner_id = make_user(connection)
    job_id, share_link_id = make_shared_video(connection, owner_id)
    voice_id = make_cloned_voice(connection, owner_id)

    make_report(connection, owner_id, subject_type="share_link", share_link_id=share_link_id, job_id=job_id)
    make_report(connection, owner_id, subject_type="voice", voice_id=voice_id, reason="voice_misuse")
    make_report(connection, owner_id, source="system", reason="job_velocity")
    for overrides in (
        {"subject_type": "share_link", "share_link_id": share_link_id, "voice_id": voice_id},
        {"subject_type": "voice", "voice_id": voice_id, "job_id": job_id},
        {"subject_type": "account", "share_link_id": share_link_id},
    ):
        with rejected(connection, "ck_content_reports_subject_columns"):
            make_report(connection, owner_id, **overrides)


def test_an_owner_can_delete_reported_content_while_its_report_is_open(connection: Connection) -> None:
    owner_id = make_user(connection)
    job_id, share_link_id = make_shared_video(connection, owner_id)
    voice_id = make_cloned_voice(connection, owner_id)
    link_report = make_report(
        connection, owner_id, subject_type="share_link", share_link_id=share_link_id, job_id=job_id
    )
    voice_report = make_report(connection, owner_id, subject_type="voice", voice_id=voice_id, reason="voice_misuse")

    connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_id})
    connection.execute(text("DELETE FROM voices WHERE id = :id"), {"id": voice_id})

    for report_id in (link_report, voice_report):
        assert column_value(connection, "content_reports", report_id, "status") == "open"
    assert column_value(connection, "content_reports", link_report, "share_link_id") is None
    assert column_value(connection, "content_reports", link_report, "job_id") is None
    assert column_value(connection, "content_reports", voice_report, "voice_id") is None


def test_reports_go_with_the_reported_user_and_survive_the_reporter_and_the_admin(connection: Connection) -> None:
    owner_id = make_user(connection)
    reporter_id = make_user(connection)
    admin_id = make_user(connection)
    kept = make_report(
        connection,
        owner_id,
        reporter_id=reporter_id,
        status="actioned",
        action="owner_suspended",
        handled_by=admin_id,
        handled_at=NOW,
        resolution="Confirmed spam.",
    )

    delete_user(connection, reporter_id)
    delete_user(connection, admin_id)

    assert column_value(connection, "content_reports", kept, "reporter_id") is None
    assert column_value(connection, "content_reports", kept, "handled_by") is None
    delete_user(connection, owner_id)
    assert count(connection, "content_reports", kept) == 0


def test_a_signed_out_report_keeps_its_contact_details(connection: Connection) -> None:
    report_id = make_report(
        connection, make_user(connection), reporter_email="Visitor@Example.com", reporter_ip="203.0.113.7"
    )

    assert column_value(connection, "content_reports", report_id, "reporter_email") == "Visitor@Example.com"
    assert str(column_value(connection, "content_reports", report_id, "reporter_ip")) == "203.0.113.7"


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"email": "nobody"}, "ck_email_suppressions_email_format"),
        ({"email": "a" * 310 + "@example.com"}, "ck_email_suppressions_email_format"),
        ({"reason": "unsubscribe"}, "ck_email_suppressions_reason"),
        ({"source_event": ""}, "ck_email_suppressions_source_event_length"),
        ({"source_event": "e" * 256}, "ck_email_suppressions_source_event_length"),
        ({"details": []}, "ck_email_suppressions_details_object"),
    ],
)
def test_email_suppression_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_suppression(connection, **overrides)


def test_a_suppressed_address_is_unique_regardless_of_case(connection: Connection) -> None:
    make_suppression(connection, email="Bounced@Example.com", reason="complaint", source_event="sns-message-1")

    with rejected(connection, "uq_email_suppressions_email"):
        make_suppression(connection, email="bounced@example.COM")


def test_a_manual_suppression_survives_its_admin(connection: Connection) -> None:
    admin_id = make_user(connection)
    suppression_id = make_suppression(connection, reason="manual", created_by=admin_id)

    delete_user(connection, admin_id)

    assert column_value(connection, "email_suppressions", suppression_id, "created_by") is None
    assert column_value(connection, "email_suppressions", suppression_id, "details") == {}


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"status": "open", "handled_at": NOW}, "ck_contact_messages_status"),
        ({"status": "handled"}, "ck_contact_messages_handled_consistent"),
        ({"handled_at": NOW}, "ck_contact_messages_handled_consistent"),
        ({"name": ""}, "ck_contact_messages_name_length"),
        ({"name": "n" * 121}, "ck_contact_messages_name_length"),
        ({"email": "asha"}, "ck_contact_messages_email_format"),
        ({"subject": ""}, "ck_contact_messages_subject_length"),
        ({"subject": "s" * 201}, "ck_contact_messages_subject_length"),
        ({"body": ""}, "ck_contact_messages_body_length"),
        ({"body": "b" * 5001}, "ck_contact_messages_body_length"),
        ({"user_agent": "u" * 513}, "ck_contact_messages_user_agent_length"),
    ],
)
def test_contact_message_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_message(connection, **overrides)


def test_a_contact_message_starts_new_and_keeps_its_text_when_the_sender_goes(connection: Connection) -> None:
    user_id = make_user(connection)
    message_id = make_message(connection, user_id=user_id, ip="198.51.100.4")

    assert column_value(connection, "contact_messages", message_id, "status") == "new"
    update(connection, "contact_messages", message_id, status="spam", handled_at=NOW)
    delete_user(connection, user_id)

    assert column_value(connection, "contact_messages", message_id, "user_id") is None
    assert column_value(connection, "contact_messages", message_id, "body") == "How do credits expire?"


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"document": "cookies"}, "ck_user_consents_document"),
        ({"version": ""}, "ck_user_consents_version_format"),
        ({"version": "-1"}, "ck_user_consents_version_format"),
        ({"version": "v" * 41}, "ck_user_consents_version_format"),
        ({"context": "import"}, "ck_user_consents_context"),
        ({"user_agent": "u" * 513}, "ck_user_consents_user_agent_length"),
    ],
)
def test_user_consent_value_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_consent(connection, make_user(connection), **overrides)


@pytest.mark.parametrize("context", ["registration", "oauth_registration", "reacceptance"])
def test_every_consent_context_is_accepted(connection: Connection, context: str) -> None:
    user_id = make_user(connection)

    make_consent(connection, user_id, context=context)
    make_consent(connection, user_id, document="privacy", context=context, ip="203.0.113.9", user_agent="Mozilla/5.0")


def test_a_consent_record_cannot_be_changed_or_deleted_directly(connection: Connection) -> None:
    consent_id = make_consent(connection, make_user(connection))

    with rejected(connection, "append-only"):
        connection.execute(text("UPDATE user_consents SET version = 'v2' WHERE id = :id"), {"id": consent_id})
    with rejected(connection, "append-only"):
        connection.execute(text("DELETE FROM user_consents WHERE id = :id"), {"id": consent_id})


def test_consent_records_go_with_their_user(connection: Connection) -> None:
    user_id = make_user(connection)
    consent_id = make_consent(connection, user_id)

    delete_user(connection, user_id)

    assert count(connection, "user_consents", consent_id) == 0


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"public_summary_md": ""}, "ck_skill_versions_public_summary_md_length"),
        ({"public_summary_md": "s" * 4001}, "ck_skill_versions_public_summary_md_length"),
        ({"public_summary_reviewed_at": NOW}, "ck_skill_versions_public_summary_review_consistent"),
        (
            {"public_summary_md": "For calm explainers.", "reviewed_by_only": True},
            "ck_skill_versions_public_summary_review_consistent",
        ),
    ],
)
def test_public_summary_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    if overrides.pop("reviewed_by_only", False):
        overrides["public_summary_reviewed_by"] = make_user(connection)

    with rejected(connection, constraint):
        make_skill_version(connection, make_system_skill(connection), **overrides)


def test_a_reviewed_summary_survives_the_reviewer(connection: Connection) -> None:
    reviewer_id = make_user(connection)
    version_id = make_skill_version(
        connection,
        make_system_skill(connection),
        public_summary_md="For calm, minimal explainers with generous spacing.",
        public_summary_reviewed_at=NOW,
        public_summary_reviewed_by=reviewer_id,
    )

    delete_user(connection, reviewer_id)

    assert column_value(connection, "skill_versions", version_id, "public_summary_reviewed_by") is None
    assert column_value(connection, "skill_versions", version_id, "public_summary_reviewed_at") == NOW


def test_an_existing_version_has_no_public_summary(connection: Connection) -> None:
    version_id = make_skill_version(connection, make_system_skill(connection))

    assert column_value(connection, "skill_versions", version_id, "public_summary_md") is None


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"blocked_at": NOW}, "ck_share_links_block_consistent"),
        ({"block_reason": "Reported for hate speech."}, "ck_share_links_block_consistent"),
        ({"blocked_at": NOW, "block_reason": ""}, "ck_share_links_block_reason_length"),
        ({"blocked_at": NOW, "block_reason": "r" * 501}, "ck_share_links_block_reason_length"),
        ({"moderator_only": True}, "ck_share_links_blocked_by_consistent"),
    ],
)
def test_share_link_block_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    owner_id = make_user(connection)
    if overrides.pop("moderator_only", False):
        overrides["blocked_by"] = make_user(connection)
    job_id = make_job(connection, owner_id)
    rendition_id = make_rendition(connection, make_render(connection, owner_id))

    with rejected(connection, constraint):
        make_share_link(connection, job_id, rendition_id, **overrides)


def test_a_block_is_independent_of_the_revoke_and_survives_its_moderator(connection: Connection) -> None:
    owner_id = make_user(connection)
    moderator_id = make_user(connection)
    _, share_link_id = make_shared_video(connection, owner_id)

    assert column_value(connection, "share_links", share_link_id, "blocked_at") is None
    update(
        connection,
        "share_links",
        share_link_id,
        blocked_at=NOW,
        blocked_by=moderator_id,
        block_reason="Confirmed copyright report.",
    )
    delete_user(connection, moderator_id)

    assert column_value(connection, "share_links", share_link_id, "revoked_at") is None
    assert column_value(connection, "share_links", share_link_id, "blocked_at") == NOW
    assert column_value(connection, "share_links", share_link_id, "blocked_by") is None
    update(connection, "share_links", share_link_id, blocked_at=None, block_reason=None)


@pytest.mark.parametrize("actor_type", ["user", "admin", "system", "api_key", "mcp_client"])
def test_every_audit_actor_type_is_accepted(connection: Connection, actor_type: str) -> None:
    insert(connection, "audit_log", actor_type=actor_type, action="tests.actor.recorded")


def test_an_unknown_audit_actor_type_is_rejected(connection: Connection) -> None:
    with rejected(connection, "ck_audit_log_actor_type"):
        insert(connection, "audit_log", actor_type="mcp_grant", action="tests.actor.recorded")


PERFORMANCE_INDEX_DEFINITIONS = [
    ("ix_jobs_user_id_status_created_at_id", "(user_id, status, created_at, id)"),
    ("ix_jobs_created_at_id", "(created_at, id)"),
    ("ix_jobs_status_created_at_id", "(status, created_at, id)"),
    ("ix_jobs_completed_at", "WHERE (completed_at IS NOT NULL)"),
    ("ix_jobs_in_flight_id", "'awaiting_approval'"),
    ("ix_jobs_awaiting_approval_id", "WHERE (status = 'awaiting_approval'::text)"),
    ("ix_publication_targets_sweep_updated_at_id", "(updated_at, id)"),
    ("ix_publication_targets_sweep_updated_at_id", "'pending'"),
    ("ix_usage_records_created_at", "(created_at) INCLUDE (cost_micros_usd)"),
    ("ix_publications_user_id_created_at_id", "(user_id, created_at, id)"),
    ("ix_publications_user_id_created_at", "(user_id, created_at)"),
]


@pytest.mark.parametrize(("name", "fragment"), PERFORMANCE_INDEX_DEFINITIONS)
def test_the_performance_indexes_have_their_measured_shape(connection: Connection, name: str, fragment: str) -> None:
    assert fragment in index_definition(connection, name)


def test_the_launch_permissions_exist_and_go_to_the_admin_role(connection: Connection) -> None:
    keys = set(connection.execute(text("SELECT key FROM permissions")).scalars())
    query = text(
        "SELECT permissions.key FROM role_permissions "
        "JOIN roles ON roles.id = role_permissions.role_id "
        "JOIN permissions ON permissions.id = role_permissions.permission_id "
        "WHERE roles.key = :role AND permissions.key IN ('moderation.manage', 'support.read', 'integrations.manage')"
    )

    assert keys == PERMISSION_KEYS
    assert keys >= LAUNCH_PERMISSION_KEYS
    assert set(connection.execute(query, {"role": "admin"}).scalars()) == LAUNCH_PERMISSION_KEYS
    assert set(connection.execute(query, {"role": "user"}).scalars()) == set()
