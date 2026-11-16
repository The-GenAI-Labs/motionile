import json
from collections.abc import Iterator
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import DBAPIError
from tests.integration.conftest import alembic_config_for

from motionile.core.config import PSYCOPG_SCHEME, with_driver
from motionile.models import metadata

EXPECTED_EXTENSIONS = {"vector", "citext", "pgcrypto"}
TASK_QUEUE_TABLES = {
    "procrastinate_jobs",
    "procrastinate_events",
    "procrastinate_periodic_defers",
    "procrastinate_workers",
}
EARLIER_TABLES = {
    "audit_log",
    "idempotency_records",
    "users",
    "user_contacts",
    "roles",
    "user_roles",
    "credentials",
    "oauth_identities",
    "sessions",
    "permissions",
    "role_permissions",
    "user_preferences",
    "system_settings",
    "feature_flags",
    "categories",
    "topics",
    "catalog_slug_history",
}
BILLING_TABLES = {
    "products",
    "billing_customers",
    "subscriptions",
    "orders",
    "payments",
    "refunds",
    "webhook_events",
    "billing_reconciliation_runs",
    "credit_wallets",
    "credit_lots",
    "credit_reservations",
    "credit_ledger",
    "usage_records",
}
MEDIA_TABLES = {
    "assets",
    "renders",
    "renditions",
    "tts_cache",
    "music_tracks",
    "voices",
    "voice_consents",
}
MEDIA_PERMISSIONS = {"render.testbed", "voices.manage", "music.manage"}
GENERATION_TABLES = {
    "jobs",
    "storyboards",
    "scenes",
    "job_events",
    "share_links",
    "prompt_templates",
    "prompt_versions",
    "eval_runs",
    "skills",
    "skill_versions",
    "skill_files",
    "skill_embeddings",
}
GENERATION_PERMISSIONS = {"prompts.manage", "skills.manage", "jobs.read_all", "evals.run"}
MEMORY_TABLES = {
    "memories",
    "rag_sources",
    "rag_chunks",
    "job_feedback",
    "job_memories",
    "job_sources",
    "job_skills",
}
PUBLISHING_TABLES = {
    "platform_specs",
    "connected_accounts",
    "account_credentials",
    "publications",
    "publication_targets",
}
PUBLISHING_PERMISSIONS = {"publishing.read_all", "publishing.specs.manage"}
LAUNCH_TABLES = {
    "api_keys",
    "mcp_clients",
    "mcp_grants",
    "mcp_refresh_tokens",
    "integration_usage",
    "content_reports",
    "email_suppressions",
    "contact_messages",
    "user_consents",
}
LAUNCH_PERMISSIONS = {"moderation.manage", "support.read", "integrations.manage"}
LAUNCH_SKILL_VERSION_COLUMNS = {"public_summary_md", "public_summary_reviewed_at", "public_summary_reviewed_by"}
LAUNCH_SHARE_LINK_COLUMNS = {"blocked_at", "blocked_by", "block_reason"}
LAUNCH_PERFORMANCE_INDEXES = {
    "ix_jobs_user_id_status_created_at_id",
    "ix_jobs_created_at_id",
    "ix_jobs_status_created_at_id",
    "ix_jobs_completed_at",
    "ix_jobs_in_flight_id",
    "ix_jobs_awaiting_approval_id",
    "ix_publication_targets_sweep_updated_at_id",
    "ix_usage_records_created_at",
    "ix_publications_user_id_created_at_id",
}
SAFETY_BRAND_TABLES = {"moderation_events", "safety_reviews", "brand_fonts", "brand_profiles", "scene_media"}
SAFETY_PERMISSIONS = {"safety.review", "safety.settings", "brand.fonts.manage"}
RUNTIME_ASSET_TABLES = {"runtime_assets"}
RUNTIME_PERMISSIONS = {"runtime.assets.manage"}
MFA_TABLES = {"mfa_factors", "mfa_recovery_codes"}
SAFETY_COLUMNS = {
    "assets": {"provenance_source", "provenance", "moderation_event_id"},
    "renditions": {"c2pa_status", "c2pa_trust", "c2pa_manifest_sha256", "c2pa_signed_at"},
    "jobs": {"ai_disclosure", "brand_profile_id"},
    "publication_targets": {"ai_disclosure_required", "ai_disclosure_applied", "ai_disclosure_method"},
}
CHECKPOINT_TABLES = {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}
APPLICATION_TABLES = (
    EARLIER_TABLES
    | BILLING_TABLES
    | MEDIA_TABLES
    | GENERATION_TABLES
    | MEMORY_TABLES
    | PUBLISHING_TABLES
    | LAUNCH_TABLES
    | SAFETY_BRAND_TABLES
    | RUNTIME_ASSET_TABLES
    | MFA_TABLES
)
HEAD_REVISION = "0016"


@pytest.fixture
def engine(scratch_database_url: str) -> Iterator[Engine]:
    sync_engine = create_engine(with_driver(scratch_database_url, PSYCOPG_SCHEME))
    command.downgrade(alembic_config_for(scratch_database_url), "base")
    yield sync_engine
    sync_engine.dispose()


@pytest.fixture
def migrated_engine(migrated_database_url: str) -> Iterator[Engine]:
    sync_engine = create_engine(with_driver(migrated_database_url, PSYCOPG_SCHEME))
    yield sync_engine
    sync_engine.dispose()


def installed_extensions(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT extname FROM pg_extension")).scalars())


def task_queue_objects(engine: Engine) -> set[str]:
    query = text(
        "SELECT tablename FROM pg_tables WHERE tablename LIKE 'procrastinate%' "
        "UNION SELECT proname FROM pg_proc WHERE proname LIKE 'procrastinate%' "
        "UNION SELECT typname FROM pg_type WHERE typname LIKE 'procrastinate%'"
    )
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def application_tables(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names()) & APPLICATION_TABLES


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        exists = connection.execute(text("SELECT to_regclass('alembic_version') IS NOT NULL")).scalar_one()
        if not exists:
            return None
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()


def constraint_names(engine: Engine, table: str) -> set[str]:
    query = text("SELECT conname FROM pg_constraint WHERE conrelid = CAST(:table AS regclass)")
    with engine.connect() as connection:
        return set(connection.execute(query, {"table": table}).scalars())


def only_application_tables(name: str | None, kind: str, _: object) -> bool:
    return kind != "table" or name in APPLICATION_TABLES


def schema_drift(engine: Engine) -> list[object]:
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": True, "include_name": only_application_tables},
        )
        return list(compare_metadata(context, metadata))


def test_upgrade_creates_everything(scratch_database_url: str, engine: Engine) -> None:
    command.upgrade(alembic_config_for(scratch_database_url), "head")

    assert installed_extensions(engine) >= EXPECTED_EXTENSIONS
    assert task_queue_objects(engine) >= TASK_QUEUE_TABLES
    assert application_tables(engine) == APPLICATION_TABLES
    assert current_revision(engine) == HEAD_REVISION


def test_models_match_the_migrated_schema(scratch_database_url: str, engine: Engine) -> None:
    command.upgrade(alembic_config_for(scratch_database_url), "head")

    assert schema_drift(engine) == []
    assert constraint_names(engine, "idempotency_records") == {
        "pk_idempotency_records",
        "fk_idempotency_records_user_id_users",
        "uq_idempotency_records_scope_user_id_key",
        "ck_idempotency_records_status",
        "ck_idempotency_records_scope_length",
        "ck_idempotency_records_key_format",
        "ck_idempotency_records_request_hash_length",
        "ck_idempotency_records_response_status_range",
        "ck_idempotency_records_completed_has_response",
        "ck_idempotency_records_in_progress_has_lock",
    }
    assert "ck_audit_log_action_format" in constraint_names(engine, "audit_log")


def test_each_revision_downgrades_and_reapplies(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")

    command.downgrade(config, "0001")
    assert application_tables(engine) == set()
    assert current_revision(engine) == "0001"

    command.downgrade(config, "base")
    assert not installed_extensions(engine) & EXPECTED_EXTENSIONS
    assert task_queue_objects(engine) == set()
    assert current_revision(engine) is None

    command.upgrade(config, "head")
    assert application_tables(engine) == APPLICATION_TABLES
    assert schema_drift(engine) == []


def database_functions(engine: Engine) -> set[str]:
    query = text("SELECT proname FROM pg_proc WHERE proname LIKE 'forbid_%'")
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def billing_permissions(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT key FROM permissions WHERE key LIKE 'billing.%'")).scalars())


def test_billing_revision_downgrades_cleanly_and_reapplies(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert len(billing_permissions(engine)) == 5
    assert database_functions(engine) == {"forbid_append_only_mutation", "forbid_used_product_financial_change"}

    command.downgrade(config, "0004")

    assert current_revision(engine) == "0004"
    assert application_tables(engine) == (
        APPLICATION_TABLES
        - BILLING_TABLES
        - MEDIA_TABLES
        - GENERATION_TABLES
        - MEMORY_TABLES
        - PUBLISHING_TABLES
        - LAUNCH_TABLES
        - SAFETY_BRAND_TABLES
        - RUNTIME_ASSET_TABLES
        - MFA_TABLES
    )
    assert billing_permissions(engine) == set()
    assert database_functions(engine) == {"forbid_append_only_mutation"}

    command.upgrade(config, "head")

    assert application_tables(engine) == APPLICATION_TABLES
    assert len(billing_permissions(engine)) == 5
    assert schema_drift(engine) == []


def media_permissions(engine: Engine) -> set[str]:
    query = text("SELECT key FROM permissions WHERE key IN ('render.testbed', 'voices.manage', 'music.manage')")
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def default_voice_foreign_keys(engine: Engine) -> set[str]:
    query = text("SELECT conname FROM pg_constraint WHERE conname = 'fk_user_preferences_default_voice_id_voices'")
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def test_media_revision_downgrades_cleanly_and_reapplies(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert media_permissions(engine) == MEDIA_PERMISSIONS
    assert default_voice_foreign_keys(engine) == {"fk_user_preferences_default_voice_id_voices"}

    command.downgrade(config, "0005")

    assert current_revision(engine) == "0005"
    assert application_tables(engine) == (
        APPLICATION_TABLES
        - MEDIA_TABLES
        - GENERATION_TABLES
        - MEMORY_TABLES
        - PUBLISHING_TABLES
        - LAUNCH_TABLES
        - SAFETY_BRAND_TABLES
        - RUNTIME_ASSET_TABLES
        - MFA_TABLES
    )
    assert media_permissions(engine) == set()
    assert default_voice_foreign_keys(engine) == set()
    assert len(billing_permissions(engine)) == 5

    command.upgrade(config, "head")

    assert application_tables(engine) == APPLICATION_TABLES
    assert media_permissions(engine) == MEDIA_PERMISSIONS
    assert default_voice_foreign_keys(engine) == {"fk_user_preferences_default_voice_id_voices"}
    assert schema_drift(engine) == []


def generation_permissions(engine: Engine) -> set[str]:
    query = text(
        "SELECT key FROM permissions WHERE key IN ('prompts.manage', 'skills.manage', 'jobs.read_all', 'evals.run')"
    )
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def checkpoint_tables(engine: Engine) -> set[str]:
    query = text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'langgraph'")
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def checkpoint_versions(engine: Engine) -> list[int]:
    with engine.connect() as connection:
        return list(connection.execute(text("SELECT v FROM langgraph.checkpoint_migrations ORDER BY v")).scalars())


def usage_job_foreign_keys(engine: Engine) -> set[str]:
    query = text("SELECT conname FROM pg_constraint WHERE conname = 'fk_usage_records_job_id_jobs'")
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def test_generation_revision_downgrades_cleanly_and_reapplies(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert generation_permissions(engine) == GENERATION_PERMISSIONS
    assert checkpoint_tables(engine) == CHECKPOINT_TABLES
    assert checkpoint_versions(engine) == list(range(10))
    assert usage_job_foreign_keys(engine) == {"fk_usage_records_job_id_jobs"}

    command.downgrade(config, "0006")

    assert current_revision(engine) == "0006"
    assert (
        application_tables(engine)
        == APPLICATION_TABLES
        - GENERATION_TABLES
        - MEMORY_TABLES
        - PUBLISHING_TABLES
        - LAUNCH_TABLES
        - SAFETY_BRAND_TABLES
        - RUNTIME_ASSET_TABLES
        - MFA_TABLES
    )
    assert generation_permissions(engine) == set()
    assert checkpoint_tables(engine) == set()
    assert usage_job_foreign_keys(engine) == set()
    assert media_permissions(engine) == MEDIA_PERMISSIONS
    assert database_functions(engine) == {"forbid_append_only_mutation", "forbid_used_product_financial_change"}

    command.upgrade(config, "head")

    assert application_tables(engine) == APPLICATION_TABLES
    assert generation_permissions(engine) == GENERATION_PERMISSIONS
    assert checkpoint_tables(engine) == CHECKPOINT_TABLES
    assert usage_job_foreign_keys(engine) == {"fk_usage_records_job_id_jobs"}
    assert schema_drift(engine) == []


MEMORY_COLUMNS = {
    "user_preferences": {"memory_enabled", "web_search_default"},
    "skills": {"layer"},
    "skill_versions": {"layer", "activated_at", "override_reason", "overridden_by", "warnings"},
}
INSERT_SKILL = text(
    "INSERT INTO skills (id, slug, name, description, visibility, status) "
    "VALUES (CAST(:id AS uuid), :slug, :slug, 'A skill.', 'system', 'active')"
)
INSERT_SKILL_VERSION = text(
    "INSERT INTO skill_versions (id, skill_id, version, body_md, frontmatter, checksum, scan_status, scanned_at) "
    "VALUES (CAST(:id AS uuid), CAST(:skill AS uuid), :version, 'body', CAST(:frontmatter AS jsonb), "
    "decode(repeat('00', 32), 'hex'), 'passed', now())"
)
POINT_SKILL_AT_VERSION = text(
    "UPDATE skills SET current_version_id = CAST(:version AS uuid) WHERE id = CAST(:skill AS uuid)"
)
INSERT_KNOWLEDGE_DOCUMENT = text(
    "INSERT INTO assets (id, kind, storage_key, content_type) "
    "VALUES (gen_random_uuid(), 'knowledge_document', :storage_key, 'application/pdf')"
)


def table_columns(engine: Engine, table: str) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns(table)}


def installed_pgvector_version(engine: Engine) -> str:
    with engine.connect() as connection:
        return connection.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar_one()


def seed_skill(engine: Engine, slug: str, layers: list[str], current: int | None) -> None:
    skill_id = str(uuid4())
    version_ids = [str(uuid4()) for _ in layers]
    with engine.begin() as connection:
        connection.execute(INSERT_SKILL, {"id": skill_id, "slug": slug})
        for number, (version_id, layer) in enumerate(zip(version_ids, layers, strict=True), start=1):
            frontmatter = json.dumps({"name": slug, "metadata": {"layer": layer}})
            connection.execute(
                INSERT_SKILL_VERSION,
                {"id": version_id, "skill": skill_id, "version": number, "frontmatter": frontmatter},
            )
        if current is not None:
            connection.execute(POINT_SKILL_AT_VERSION, {"version": version_ids[current - 1], "skill": skill_id})


def skill_layers(engine: Engine) -> dict[str, str]:
    with engine.connect() as connection:
        return {row[0]: row[1] for row in connection.execute(text("SELECT slug, layer FROM skills")).all()}


def version_layers(engine: Engine, slug: str) -> list[str]:
    query = text(
        "SELECT skill_versions.layer FROM skill_versions JOIN skills ON skills.id = skill_versions.skill_id "
        "WHERE skills.slug = :slug ORDER BY skill_versions.version"
    )
    with engine.connect() as connection:
        return list(connection.execute(query, {"slug": slug}).scalars())


def asset_kinds(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(connection.execute(text("SELECT kind FROM assets")).scalars())


def test_the_memory_revision_downgrades_cleanly_and_reapplies(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert application_tables(engine) == APPLICATION_TABLES
    for table, columns in MEMORY_COLUMNS.items():
        assert columns <= table_columns(engine, table)

    command.downgrade(config, "0007")

    assert current_revision(engine) == "0007"
    assert application_tables(engine) == (
        APPLICATION_TABLES
        - MEMORY_TABLES
        - PUBLISHING_TABLES
        - LAUNCH_TABLES
        - SAFETY_BRAND_TABLES
        - RUNTIME_ASSET_TABLES
        - MFA_TABLES
    )
    for table, columns in MEMORY_COLUMNS.items():
        assert not columns & table_columns(engine, table)
    assert "ck_assets_kind" in constraint_names(engine, "assets")
    assert generation_permissions(engine) == GENERATION_PERMISSIONS

    command.upgrade(config, "head")

    assert current_revision(engine) == HEAD_REVISION
    assert application_tables(engine) == APPLICATION_TABLES
    assert schema_drift(engine) == []


def test_the_memory_revision_backfills_the_layer_of_existing_skills(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "0007")
    seed_skill(engine, "visual-skill", ["visual"], current=1)
    seed_skill(engine, "never-pointed", ["style", "domain"], current=None)
    seed_skill(engine, "rolled-back", ["style", "visual"], current=1)

    command.upgrade(config, "head")

    assert skill_layers(engine) == {"visual-skill": "visual", "never-pointed": "domain", "rolled-back": "style"}
    assert version_layers(engine, "visual-skill") == ["visual"]
    assert version_layers(engine, "never-pointed") == ["style", "domain"]
    assert version_layers(engine, "rolled-back") == ["style", "visual"]
    query = text("SELECT DISTINCT warnings, activated_at, override_reason, overridden_by FROM skill_versions")
    with engine.connect() as connection:
        assert connection.execute(query).all() == [([], None, None, None)]
    assert schema_drift(engine) == []


def test_the_memory_revision_stops_when_a_skill_version_has_no_layer(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "0007")
    skill_id = str(uuid4())
    with engine.begin() as connection:
        connection.execute(INSERT_SKILL, {"id": skill_id, "slug": "layerless"})
        connection.execute(
            INSERT_SKILL_VERSION,
            {"id": str(uuid4()), "skill": skill_id, "version": 1, "frontmatter": json.dumps({"name": "layerless"})},
        )

    with pytest.raises(DBAPIError, match="layer"):
        command.upgrade(config, "head")

    assert current_revision(engine) == "0007"
    assert application_tables(engine) == (
        APPLICATION_TABLES
        - MEMORY_TABLES
        - PUBLISHING_TABLES
        - LAUNCH_TABLES
        - SAFETY_BRAND_TABLES
        - RUNTIME_ASSET_TABLES
        - MFA_TABLES
    )
    assert not {"layer"} & table_columns(engine, "skills")


def test_uploaded_knowledge_documents_are_a_valid_asset_kind_until_the_downgrade(
    scratch_database_url: str, engine: Engine
) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    with engine.begin() as connection:
        connection.execute(INSERT_KNOWLEDGE_DOCUMENT, {"storage_key": f"knowledge/{uuid4()}.pdf"})
    assert asset_kinds(engine) == ["knowledge_document"]

    command.downgrade(config, "0007")

    assert asset_kinds(engine) == []
    with pytest.raises(DBAPIError, match="ck_assets_kind"), engine.begin() as connection:
        connection.execute(INSERT_KNOWLEDGE_DOCUMENT, {"storage_key": f"knowledge/{uuid4()}.pdf"})


def publishing_permissions(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT key FROM permissions WHERE key LIKE 'publishing.%'")).scalars())


def usage_publication_foreign_keys(engine: Engine) -> set[str]:
    query = text("SELECT conname FROM pg_constraint WHERE conname = 'fk_usage_records_publication_id_publications'")
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def test_the_publishing_revision_downgrades_cleanly_and_reapplies(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert publishing_permissions(engine) == PUBLISHING_PERMISSIONS
    assert usage_publication_foreign_keys(engine) == {"fk_usage_records_publication_id_publications"}

    command.downgrade(config, "0008")

    assert current_revision(engine) == "0008"
    assert (
        application_tables(engine)
        == APPLICATION_TABLES
        - PUBLISHING_TABLES
        - LAUNCH_TABLES
        - SAFETY_BRAND_TABLES
        - RUNTIME_ASSET_TABLES
        - MFA_TABLES
    )
    assert publishing_permissions(engine) == set()
    assert usage_publication_foreign_keys(engine) == set()
    assert generation_permissions(engine) == GENERATION_PERMISSIONS

    command.upgrade(config, "head")

    assert current_revision(engine) == HEAD_REVISION
    assert application_tables(engine) == APPLICATION_TABLES
    assert publishing_permissions(engine) == PUBLISHING_PERMISSIONS
    assert usage_publication_foreign_keys(engine) == {"fk_usage_records_publication_id_publications"}
    assert schema_drift(engine) == []


def launch_permissions(engine: Engine) -> set[str]:
    query = text(
        "SELECT key FROM permissions WHERE key IN ('moderation.manage', 'support.read', 'integrations.manage')"
    )
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def admin_launch_permissions(engine: Engine) -> set[str]:
    query = text(
        "SELECT permissions.key FROM role_permissions "
        "JOIN roles ON roles.id = role_permissions.role_id "
        "JOIN permissions ON permissions.id = role_permissions.permission_id "
        "WHERE roles.key = 'admin' "
        "AND permissions.key IN ('moderation.manage', 'support.read', 'integrations.manage')"
    )
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def append_only_triggers(engine: Engine) -> set[str]:
    query = text("SELECT tgname FROM pg_trigger WHERE tgname = 'trg_user_consents_append_only'")
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def performance_indexes(engine: Engine) -> set[str]:
    query = text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public' AND indexname = ANY(:names)")
    with engine.connect() as connection:
        return set(connection.execute(query, {"names": sorted(LAUNCH_PERFORMANCE_INDEXES)}).scalars())


def actor_type_check(engine: Engine) -> str:
    query = text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'ck_audit_log_actor_type'")
    with engine.connect() as connection:
        return connection.execute(query).scalar_one()


def test_the_launch_revision_refuses_to_downgrade_over_mcp_audit_entries(
    scratch_database_url: str, engine: Engine
) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO audit_log (id, actor_type, action) "
                "VALUES (gen_random_uuid(), 'mcp_client', 'tests.mcp.recorded')"
            )
        )

    with pytest.raises(DBAPIError, match="mcp_client"):
        command.downgrade(config, "0009")

    assert current_revision(engine) == HEAD_REVISION
    assert application_tables(engine) == APPLICATION_TABLES
    with engine.begin() as connection:
        connection.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        connection.execute(text("DELETE FROM audit_log WHERE actor_type = 'mcp_client'"))
    command.downgrade(config, "0009")
    assert current_revision(engine) == "0009"
    command.upgrade(config, "head")
    assert schema_drift(engine) == []


def test_the_launch_revision_downgrades_cleanly_and_reapplies(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert launch_permissions(engine) == LAUNCH_PERMISSIONS
    assert admin_launch_permissions(engine) == LAUNCH_PERMISSIONS
    assert table_columns(engine, "skill_versions") >= LAUNCH_SKILL_VERSION_COLUMNS
    assert table_columns(engine, "share_links") >= LAUNCH_SHARE_LINK_COLUMNS
    assert performance_indexes(engine) == LAUNCH_PERFORMANCE_INDEXES
    assert "'mcp_client'" in actor_type_check(engine)
    assert append_only_triggers(engine) == {"trg_user_consents_append_only"}

    command.downgrade(config, "0009")

    assert current_revision(engine) == "0009"
    assert (
        application_tables(engine)
        == APPLICATION_TABLES - LAUNCH_TABLES - SAFETY_BRAND_TABLES - RUNTIME_ASSET_TABLES - MFA_TABLES
    )
    assert launch_permissions(engine) == set()
    assert not LAUNCH_SKILL_VERSION_COLUMNS & table_columns(engine, "skill_versions")
    assert not LAUNCH_SHARE_LINK_COLUMNS & table_columns(engine, "share_links")
    assert performance_indexes(engine) == set()
    assert "'mcp_client'" not in actor_type_check(engine)
    assert "'api_key'" in actor_type_check(engine)
    assert append_only_triggers(engine) == set()
    assert publishing_permissions(engine) == PUBLISHING_PERMISSIONS

    command.upgrade(config, "head")

    assert current_revision(engine) == HEAD_REVISION
    assert application_tables(engine) == APPLICATION_TABLES
    assert launch_permissions(engine) == LAUNCH_PERMISSIONS
    assert schema_drift(engine) == []


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE user_consents SET version = 'changed' WHERE id = :id",
        "DELETE FROM user_consents WHERE id = :id",
    ],
)
def test_consent_records_are_append_only(migrated_engine: Engine, statement: str) -> None:
    with migrated_engine.begin() as connection:
        user_id = connection.execute(
            text("INSERT INTO users (id) VALUES (gen_random_uuid()) RETURNING id")
        ).scalar_one()
        consent_id = connection.execute(
            text(
                "INSERT INTO user_consents (id, user_id, document, version, accepted_at, context) "
                "VALUES (gen_random_uuid(), :user_id, 'terms', '2026-11-04', now(), 'registration') RETURNING id"
            ),
            {"user_id": user_id},
        ).scalar_one()

    with pytest.raises(DBAPIError, match="append-only"), migrated_engine.begin() as connection:
        connection.execute(text(statement), {"id": consent_id})

    with migrated_engine.begin() as connection:
        connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})


def test_deleting_a_user_removes_their_consent_records(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        user_id = connection.execute(
            text("INSERT INTO users (id) VALUES (gen_random_uuid()) RETURNING id")
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO user_consents (id, user_id, document, version, accepted_at, context) "
                "VALUES (gen_random_uuid(), :user_id, 'privacy', '2026-11-04', now(), 'registration')"
            ),
            {"user_id": user_id},
        )

    with migrated_engine.begin() as connection:
        connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        remaining = connection.execute(
            text("SELECT count(*) FROM user_consents WHERE user_id = :id"), {"id": user_id}
        ).scalar_one()

    assert remaining == 0


def test_the_installed_pgvector_meets_the_minimum_version(migrated_engine: Engine) -> None:
    numbers = [int(part) for part in installed_pgvector_version(migrated_engine).split(".")]

    assert tuple(numbers) >= (0, 8, 0)


def insert_audit_row(engine: Engine) -> str:
    with engine.begin() as connection:
        return str(
            connection.execute(
                text(
                    "INSERT INTO audit_log (id, actor_type, action) "
                    "VALUES (gen_random_uuid(), 'system', 'tests.row.created') RETURNING id"
                )
            ).scalar_one()
        )


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_log SET action = 'tests.row.changed' WHERE id = :id",
        "DELETE FROM audit_log WHERE id = :id",
    ],
)
def test_audit_log_is_append_only(migrated_engine: Engine, statement: str) -> None:
    row_id = insert_audit_row(migrated_engine)

    with pytest.raises(DBAPIError, match="append-only"), migrated_engine.begin() as connection:
        connection.execute(text(statement), {"id": row_id})


def test_audit_log_allows_explicit_retention_purge(migrated_engine: Engine) -> None:
    row_id = insert_audit_row(migrated_engine)

    with migrated_engine.begin() as connection:
        connection.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        deleted = connection.execute(text("DELETE FROM audit_log WHERE id = :id"), {"id": row_id}).rowcount

    assert deleted == 1


@pytest.mark.parametrize(("actor_type", "action"), [("robot", "tests.row.created"), ("system", "NotDotted")])
def test_audit_log_check_constraints(migrated_engine: Engine, actor_type: str, action: str) -> None:
    statement = text("INSERT INTO audit_log (id, actor_type, action) VALUES (gen_random_uuid(), :actor_type, :action)")
    with pytest.raises(DBAPIError, match="ck_audit_log"), migrated_engine.begin() as connection:
        connection.execute(statement, {"actor_type": actor_type, "action": action})


def safety_permissions(engine: Engine) -> set[str]:
    query = text("SELECT key FROM permissions WHERE key IN ('safety.review', 'safety.settings', 'brand.fonts.manage')")
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def check_definition(engine: Engine, name: str) -> str:
    query = text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name")
    with engine.connect() as connection:
        return connection.execute(query, {"name": name}).scalar_one()


def safety_triggers(engine: Engine) -> set[str]:
    query = text("SELECT tgname FROM pg_trigger WHERE tgname = 'trg_moderation_events_append_only'")
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def test_the_safety_revision_downgrades_cleanly_and_reapplies(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert safety_permissions(engine) == SAFETY_PERMISSIONS
    assert safety_triggers(engine) == {"trg_moderation_events_append_only"}
    for table, columns in SAFETY_COLUMNS.items():
        assert columns <= table_columns(engine, table)
    assert "'held'" in check_definition(engine, "ck_jobs_status")
    assert "'format'" in check_definition(engine, "ck_skills_layer")

    command.downgrade(config, "0010")

    assert current_revision(engine) == "0010"
    assert application_tables(engine) == APPLICATION_TABLES - SAFETY_BRAND_TABLES - RUNTIME_ASSET_TABLES - MFA_TABLES
    assert safety_permissions(engine) == set()
    assert safety_triggers(engine) == set()
    for table, columns in SAFETY_COLUMNS.items():
        assert not columns & table_columns(engine, table)
    assert "'held'" not in check_definition(engine, "ck_jobs_status")
    assert "'format'" not in check_definition(engine, "ck_skill_versions_layer")
    assert "'logo'" not in check_definition(engine, "ck_assets_kind")
    assert launch_permissions(engine) == LAUNCH_PERMISSIONS

    command.upgrade(config, "head")

    assert current_revision(engine) == HEAD_REVISION
    assert application_tables(engine) == APPLICATION_TABLES
    assert safety_permissions(engine) == SAFETY_PERMISSIONS
    assert schema_drift(engine) == []


GUARDED_ROWS = [
    (
        "INSERT INTO moderation_events (id, subject_type, check_type, provider, decision, content_sha256) "
        "VALUES (gen_random_uuid(), 'avatar', 'child_safety', 'fake', 'block', decode(repeat('00', 32), 'hex'))",
        "child_safety",
    ),
    (
        "INSERT INTO jobs (id, user_id, source, query, status) "
        "VALUES (gen_random_uuid(), (INSERT_USER), 'query', 'How do tides work?', 'held')",
        "held",
    ),
    (
        "INSERT INTO skills (id, slug, name, description, layer, visibility, status) "
        "VALUES (gen_random_uuid(), 'promo-ad', 'Promo ad', 'A format.', 'format', 'system', 'active')",
        "format",
    ),
    (
        "INSERT INTO assets (id, kind, storage_key, content_type) "
        "VALUES (gen_random_uuid(), 'scene_image', 'media/u/x/scene-media/y/16x9.webp', 'image/webp')",
        "scene media",
    ),
]


@pytest.mark.parametrize(("statement", "message"), GUARDED_ROWS)
def test_the_safety_revision_refuses_to_downgrade_over_phase_13_rows(
    scratch_database_url: str, engine: Engine, statement: str, message: str
) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    with engine.begin() as connection:
        user_id = connection.execute(
            text("INSERT INTO users (id) VALUES (gen_random_uuid()) RETURNING id")
        ).scalar_one()
        connection.execute(text(statement.replace("(INSERT_USER)", f"'{user_id}'::uuid")))

    with pytest.raises(DBAPIError, match=message):
        command.downgrade(config, "0010")

    assert current_revision(engine) == HEAD_REVISION
    assert application_tables(engine) == APPLICATION_TABLES
    with engine.begin() as connection:
        connection.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        connection.execute(text("DELETE FROM moderation_events WHERE check_type = 'child_safety'"))
        connection.execute(text("DELETE FROM skills WHERE layer = 'format'"))
        connection.execute(text("DELETE FROM assets WHERE kind = 'scene_image'"))
    command.downgrade(config, "0010")
    command.upgrade(config, "head")
    assert schema_drift(engine) == []


def runtime_permissions(engine: Engine) -> set[str]:
    query = text("SELECT key FROM permissions WHERE key = 'runtime.assets.manage'")
    with engine.connect() as connection:
        return set(connection.execute(query).scalars())


def admin_runtime_grants(engine: Engine) -> int:
    query = text(
        "SELECT count(*) FROM role_permissions JOIN roles ON roles.id = role_permissions.role_id "
        "JOIN permissions ON permissions.id = role_permissions.permission_id "
        "WHERE roles.key = 'admin' AND permissions.key = 'runtime.assets.manage'"
    )
    with engine.connect() as connection:
        return int(connection.execute(query).scalar_one())


def test_the_runtime_libraries_revision_downgrades_cleanly_and_reapplies(
    scratch_database_url: str, engine: Engine
) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert runtime_permissions(engine) == RUNTIME_PERMISSIONS
    assert admin_runtime_grants(engine) == 1
    assert "uq_runtime_assets_slug" in constraint_names(engine, "runtime_assets")

    command.downgrade(config, "0011")

    assert current_revision(engine) == "0011"
    assert application_tables(engine) == APPLICATION_TABLES - RUNTIME_ASSET_TABLES - MFA_TABLES
    assert runtime_permissions(engine) == set()
    assert safety_permissions(engine) == SAFETY_PERMISSIONS

    command.upgrade(config, "head")

    assert current_revision(engine) == HEAD_REVISION
    assert application_tables(engine) == APPLICATION_TABLES
    assert runtime_permissions(engine) == RUNTIME_PERMISSIONS
    assert admin_runtime_grants(engine) == 1
    assert schema_drift(engine) == []


RUNTIME_ASSET_INSERT = (
    "INSERT INTO runtime_assets (id, kind, slug, title, description, tags, storage_key, content_type, size_bytes, "
    "sha256, licence, licence_url, source_url, author) VALUES (gen_random_uuid(), :kind, :slug, 'Title', "
    "'Description', CAST(:tags AS text[]), 'runtime-assets/x/asset.json', :content_type, 10, "
    "decode(repeat('00', 32), 'hex'), 'CC0-1.0', 'https://creativecommons.org/publicdomain/zero/1.0/', "
    "'https://motionile.example/', 'Motionile')"
)
VALID_RUNTIME_ASSET = {
    "kind": "lottie",
    "slug": "icon-check",
    "tags": "{icon,success}",
    "content_type": "application/json",
}


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "video"},
        {"slug": "Icon Check"},
        {"slug": "icon--check"},
        {"tags": "{Icon}"},
        {"tags": "{a,b,c,d,e,f,g,h,i,j,k,l,m}"},
        {"content_type": "model/gltf-binary"},
        {"kind": "texture", "content_type": "image/svg+xml"},
    ],
)
def test_runtime_asset_checks_reject_bad_rows(migrated_engine: Engine, overrides: dict[str, str]) -> None:
    with pytest.raises(DBAPIError), migrated_engine.begin() as connection:
        connection.execute(text(RUNTIME_ASSET_INSERT), {**VALID_RUNTIME_ASSET, **overrides})


def test_runtime_asset_slugs_are_unique(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        connection.execute(text(RUNTIME_ASSET_INSERT), VALID_RUNTIME_ASSET)
        with pytest.raises(DBAPIError):
            connection.execute(text(RUNTIME_ASSET_INSERT), VALID_RUNTIME_ASSET)
        transaction.rollback()


def test_the_mfa_revision_downgrades_cleanly_and_reapplies(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert "mfa_verified_at" in table_columns(engine, "sessions")
    assert "uq_mfa_factors_user_id_kind" in constraint_names(engine, "mfa_factors")
    assert "ck_mfa_recovery_codes_code_hash_argon2id" in constraint_names(engine, "mfa_recovery_codes")

    command.downgrade(config, "0012")

    assert current_revision(engine) == "0012"
    assert application_tables(engine) == APPLICATION_TABLES - MFA_TABLES
    assert "mfa_verified_at" not in table_columns(engine, "sessions")
    assert runtime_permissions(engine) == RUNTIME_PERMISSIONS

    command.upgrade(config, "head")

    assert current_revision(engine) == HEAD_REVISION
    assert application_tables(engine) == APPLICATION_TABLES
    assert schema_drift(engine) == []


MFA_FACTOR_INSERT = (
    "INSERT INTO mfa_factors (id, user_id, kind, secret_ciphertext, secret_nonce, key_version, confirmed_at, "
    "last_used_step) VALUES (gen_random_uuid(), :user_id, :kind, decode(repeat('00', :ciphertext), 'hex'), "
    "decode(repeat('00', :nonce), 'hex'), :key_version, CAST(:confirmed_at AS timestamptz), :last_used_step)"
)
VALID_MFA_FACTOR: dict[str, object] = {
    "kind": "totp",
    "ciphertext": 36,
    "nonce": 12,
    "key_version": 1,
    "confirmed_at": "2026-11-14T00:00:00Z",
    "last_used_step": 1,
}


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "sms"},
        {"nonce": 8},
        {"ciphertext": 16},
        {"key_version": 0},
        {"last_used_step": -1},
        {"confirmed_at": None},
    ],
)
def test_mfa_factor_checks_reject_bad_rows(migrated_engine: Engine, overrides: dict[str, object]) -> None:
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        user_id = connection.execute(
            text("INSERT INTO users (id) VALUES (gen_random_uuid()) RETURNING id")
        ).scalar_one()
        with pytest.raises(DBAPIError, match="ck_mfa_factors"):
            connection.execute(text(MFA_FACTOR_INSERT), {**VALID_MFA_FACTOR, **overrides, "user_id": user_id})
        transaction.rollback()


def test_recovery_codes_must_be_argon2id_hashes_and_cascade_with_the_user(migrated_engine: Engine) -> None:
    insert = text(
        "INSERT INTO mfa_recovery_codes (id, user_id, code_hash) VALUES (gen_random_uuid(), :user_id, :code_hash)"
    )
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        user_id = connection.execute(
            text("INSERT INTO users (id) VALUES (gen_random_uuid()) RETURNING id")
        ).scalar_one()
        connection.execute(insert, {"user_id": user_id, "code_hash": "$argon2id$v=19$m=65536,t=3,p=4$x$y"})
        connection.execute(text(MFA_FACTOR_INSERT), {**VALID_MFA_FACTOR, "user_id": user_id})
        nested = connection.begin_nested()
        with pytest.raises(DBAPIError, match="ck_mfa_recovery_codes_code_hash_argon2id"):
            connection.execute(insert, {"user_id": user_id, "code_hash": "abcd-efgh-jk"})
        nested.rollback()
        connection.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
        remaining = connection.execute(
            text(
                "SELECT (SELECT count(*) FROM mfa_recovery_codes WHERE user_id = :id) "
                "+ (SELECT count(*) FROM mfa_factors WHERE user_id = :id)"
            ),
            {"id": user_id},
        ).scalar_one()
        transaction.rollback()

    assert remaining == 0


ONBOARDING_COLUMNS = {"tour_started_at", "tour_dismissed_at", "welcome_dismissed_entry_id"}
MEDIA_USAGE_GRANTS = text(
    "SELECT roles.key FROM role_permissions JOIN roles ON roles.id = role_permissions.role_id "
    "JOIN permissions ON permissions.id = role_permissions.permission_id "
    "WHERE permissions.key = 'media.usage.read' ORDER BY roles.key"
)
MEDIA_USAGE_PERMISSION_COUNT = text("SELECT count(*) FROM permissions WHERE key = 'media.usage.read'")


def media_usage_roles(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(connection.execute(MEDIA_USAGE_GRANTS).scalars())


def test_the_preferences_and_uploads_revision_downgrades_cleanly_and_reapplies(
    scratch_database_url: str, engine: Engine
) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert table_columns(engine, "user_preferences") >= ONBOARDING_COLUMNS
    assert media_usage_roles(engine) == ["admin"]

    command.downgrade(config, "0013")

    assert current_revision(engine) == "0013"
    assert not table_columns(engine, "user_preferences") & ONBOARDING_COLUMNS
    assert media_usage_roles(engine) == []
    with engine.connect() as connection:
        assert connection.execute(MEDIA_USAGE_PERMISSION_COUNT).scalar_one() == 0

    command.upgrade(config, "head")

    assert current_revision(engine) == HEAD_REVISION
    assert table_columns(engine, "user_preferences") >= ONBOARDING_COLUMNS
    assert schema_drift(engine) == []


def test_every_role_that_could_read_jobs_receives_the_media_usage_permission(
    scratch_database_url: str, engine: Engine
) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "0013")
    with engine.begin() as connection:
        role_id = connection.execute(
            text("INSERT INTO roles (id, key, name) VALUES (gen_random_uuid(), 'analyst', 'Analyst') RETURNING id")
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO role_permissions (role_id, permission_id) "
                "SELECT :role_id, id FROM permissions WHERE key = 'jobs.read_all'"
            ),
            {"role_id": role_id},
        )

    command.upgrade(config, "head")

    assert media_usage_roles(engine) == ["admin", "analyst"]


def test_the_mcp_hardening_revision_downgrades_cleanly_and_reapplies(scratch_database_url: str, engine: Engine) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    assert {"jwks_uri", "allowed_scopes"} <= table_columns(engine, "mcp_clients")
    assert "ck_mcp_clients_allowed_scopes_valid" in constraint_names(engine, "mcp_clients")

    command.downgrade(config, "0014")

    assert current_revision(engine) == "0014"
    assert not {"jwks_uri", "allowed_scopes"} & table_columns(engine, "mcp_clients")

    command.upgrade(config, "head")

    assert current_revision(engine) == HEAD_REVISION
    assert schema_drift(engine) == []


def test_the_mcp_hardening_downgrade_refuses_while_a_client_has_a_scope_ceiling(
    scratch_database_url: str, engine: Engine
) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO mcp_clients (id, client_id, registration_type, name, redirect_uris, "
                "token_endpoint_auth_method, allowed_scopes) VALUES (gen_random_uuid(), 'capped-client', 'dynamic', "
                "'Capped', ARRAY['https://capped.example/callback'], 'none', ARRAY['videos:read'])"
            )
        )

    with pytest.raises(DBAPIError, match="scope ceilings"):
        command.downgrade(config, "0014")

    assert current_revision(engine) == HEAD_REVISION


MCP_CLIENT_INSERT = (
    "INSERT INTO mcp_clients (id, client_id, registration_type, name, redirect_uris, token_endpoint_auth_method, "
    "jwks_uri, allowed_scopes) VALUES (gen_random_uuid(), :client_id, :registration_type, 'Agent', "
    "ARRAY['https://agent.example/callback'], :method, :jwks_uri, CAST(:allowed_scopes AS text[]))"
)
VALID_KEY_CLIENT: dict[str, object] = {
    "client_id": "https://agent.example/client.json",
    "registration_type": "metadata_document",
    "method": "private_key_jwt",
    "jwks_uri": "https://agent.example/jwks.json",
    "allowed_scopes": "{videos:read}",
}


@pytest.mark.parametrize(
    "overrides",
    [
        {"jwks_uri": None},
        {"registration_type": "dynamic", "client_id": "dynamic-key-client"},
        {"jwks_uri": "http://agent.example/jwks.json"},
        {"allowed_scopes": "{}"},
        {"allowed_scopes": "{offline_access}"},
        {"method": "none"},
    ],
)
def test_mcp_client_hardening_checks_reject_bad_rows(migrated_engine: Engine, overrides: dict[str, object]) -> None:
    other = {**VALID_KEY_CLIENT, "client_id": "https://other.example/client.json", **overrides}
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        connection.execute(text(MCP_CLIENT_INSERT), VALID_KEY_CLIENT)
        nested = connection.begin_nested()
        with pytest.raises(DBAPIError, match="ck_mcp_clients"):
            connection.execute(text(MCP_CLIENT_INSERT), other)
        nested.rollback()
        transaction.rollback()


PURGE_FUNCTIONS = {"motionile_purge_job_events", "motionile_purge_moderation_events", "motionile_purge_user_consents"}
PURGE_FUNCTION_FACTS = text(
    "SELECT proname, prosecdef, has_function_privilege('public', oid, 'EXECUTE'), "
    "coalesce(array_to_string(proconfig, ','), '') "
    "FROM pg_proc WHERE proname LIKE 'motionile_purge_%'"
)
PROBE_ROLE = "motionile_purge_probe"
JOB_EVENT_PURGE = "motionile_purge_job_events(timestamptz, integer)"


def purge_function_facts(engine: Engine) -> dict[str, tuple[bool, bool, str]]:
    with engine.connect() as connection:
        rows = connection.execute(PURGE_FUNCTION_FACTS).all()
    return {str(row[0]): (bool(row[1]), bool(row[2]), str(row[3])) for row in rows}


def test_the_owner_purge_revision_creates_definer_purges_and_downgrades_cleanly(
    scratch_database_url: str, engine: Engine
) -> None:
    config = alembic_config_for(scratch_database_url)
    command.upgrade(config, "head")

    facts = purge_function_facts(engine)
    assert set(facts) == PURGE_FUNCTIONS
    for definer, public_execute, config_line in facts.values():
        assert definer
        assert not public_execute
        assert "search_path=pg_catalog, public, pg_temp" in config_line

    command.downgrade(config, "-1")
    assert purge_function_facts(engine) == {}
    command.upgrade(config, "head")
    assert set(purge_function_facts(engine)) == PURGE_FUNCTIONS


def test_a_role_that_is_not_the_owner_cannot_purge_with_the_flag_but_can_through_the_function(
    migrated_engine: Engine,
) -> None:
    with migrated_engine.connect() as connection:
        transaction = connection.begin()
        connection.execute(text(f"CREATE ROLE {PROBE_ROLE} NOLOGIN"))
        connection.execute(text(f"GRANT SELECT, INSERT, DELETE ON job_events, jobs, users TO {PROBE_ROLE}"))
        connection.execute(text(f"GRANT EXECUTE ON FUNCTION {JOB_EVENT_PURGE} TO {PROBE_ROLE}"))
        user_id = connection.execute(
            text("INSERT INTO users (id) VALUES (gen_random_uuid()) RETURNING id")
        ).scalar_one()
        job_id = connection.execute(
            text(
                "INSERT INTO jobs (id, user_id, source, query, status) "
                "VALUES (gen_random_uuid(), :user_id, 'query', 'q', 'queued') RETURNING id"
            ),
            {"user_id": user_id},
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO job_events (id, job_id, type, created_at) "
                "VALUES (gen_random_uuid(), :job_id, 'job.created', now() - interval '91 days'), "
                "(gen_random_uuid(), :job_id, 'job.created', now() - interval '1 day')"
            ),
            {"job_id": job_id},
        )
        connection.execute(text(f"SET LOCAL ROLE {PROBE_ROLE}"))
        connection.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        nested = connection.begin_nested()
        with pytest.raises(DBAPIError, match="append-only"):
            connection.execute(text("DELETE FROM job_events WHERE job_id = :job_id"), {"job_id": job_id})
        nested.rollback()
        removed = connection.execute(
            text("SELECT motionile_purge_job_events(now() + interval '10 years', 100000)")
        ).scalar_one()
        remaining = connection.execute(
            text("SELECT count(*) FROM job_events WHERE job_id = :job_id"), {"job_id": job_id}
        ).scalar_one()
        transaction.rollback()

    assert removed >= 1
    assert remaining == 1
