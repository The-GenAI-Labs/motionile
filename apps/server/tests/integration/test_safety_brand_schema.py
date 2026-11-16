from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from sqlalchemy import Connection, create_engine, text
from tests.integration.test_generation_schema import make_job, make_scene, make_storyboard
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
from motionile.modules.access import PERMISSION_KEYS

NOW = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)
SAFETY_PERMISSION_KEYS = {"safety.review", "safety.settings", "brand.fonts.manage"}
ADMIN_SAFETY_KEYS = {"safety.review", "brand.fonts.manage"}
PALETTE = {
    "background": "#0B0B0F",
    "surface": "#16161D",
    "text": "#F5F5F7",
    "mutedText": "#A1A1AA",
    "accent": "#7C5CFF",
    "secondary": "#22D3EE",
}
EXPECTED_CONSTRAINTS = {
    "moderation_events": {
        "pk_moderation_events",
        "fk_moderation_events_user_id_users",
        "fk_moderation_events_job_id_jobs",
        "ck_moderation_events_subject_type",
        "ck_moderation_events_check_type",
        "ck_moderation_events_provider_format",
        "ck_moderation_events_model_length",
        "ck_moderation_events_decision",
        "ck_moderation_events_reason_code_format",
        "ck_moderation_events_top_category_length",
        "ck_moderation_events_category_scores_object",
        "ck_moderation_events_content_sha256_length",
        "ck_moderation_events_excerpt_length",
        "ck_moderation_events_excerpt_text_checks",
        "ck_moderation_events_request_id_length",
        "ck_moderation_events_latency_non_negative",
    },
    "safety_reviews": {
        "pk_safety_reviews",
        "fk_safety_reviews_event_id_moderation_events",
        "fk_safety_reviews_user_id_users",
        "fk_safety_reviews_job_id_jobs",
        "fk_safety_reviews_reviewer_id_users",
        "uq_safety_reviews_event_id",
        "ck_safety_reviews_subject_type",
        "ck_safety_reviews_status",
        "ck_safety_reviews_resolution_consistent",
        "ck_safety_reviews_reviewer_consistent",
        "ck_safety_reviews_legal_hold_restricted",
        "ck_safety_reviews_notes_length",
    },
    "brand_fonts": {
        "pk_brand_fonts",
        "ck_brand_fonts_key_format",
        "ck_brand_fonts_family_format",
        "ck_brand_fonts_category",
        "ck_brand_fonts_scripts_valid",
        "ck_brand_fonts_weights_valid",
        "ck_brand_fonts_license_recorded",
        "ck_brand_fonts_upstream_url_format",
        "ck_brand_fonts_source_recorded",
        "ck_brand_fonts_reserved_font_name_length",
        "ck_brand_fonts_sort_order_non_negative",
    },
    "brand_profiles": {
        "pk_brand_profiles",
        "fk_brand_profiles_user_id_users",
        "fk_brand_profiles_heading_font_brand_fonts",
        "fk_brand_profiles_body_font_brand_fonts",
        "fk_brand_profiles_logo_asset_id_assets",
        "uq_brand_profiles_user_id_name",
        "ck_brand_profiles_name_length",
        "ck_brand_profiles_niche_length",
        "ck_brand_profiles_audience_length",
        "ck_brand_profiles_tone_preset",
        "ck_brand_profiles_tone_notes_length",
        "ck_brand_profiles_language_format",
        "ck_brand_profiles_palette_object",
        "ck_brand_profiles_logo_variants_object",
        "ck_brand_profiles_intro_object",
        "ck_brand_profiles_watermark_object",
        "ck_brand_profiles_caption_style_object",
        "ck_brand_profiles_end_card_object",
        "ck_brand_profiles_pronunciation_sync_object",
        "ck_brand_profiles_default_hashtags_size",
        "ck_brand_profiles_banned_words_size",
        "ck_brand_profiles_pronunciations_array",
    },
    "scene_media": {
        "pk_scene_media",
        "fk_scene_media_scene_id_scenes",
        "fk_scene_media_user_id_users",
        "fk_scene_media_asset_id_assets",
        "fk_scene_media_sequence_asset_id_assets",
        "uq_scene_media_scene_id_request_key",
        "ck_scene_media_request_key_format",
        "ck_scene_media_role",
        "ck_scene_media_source",
        "ck_scene_media_status",
        "ck_scene_media_variants_object",
        "ck_scene_media_attempts_range",
        "ck_scene_media_failure_code_format",
        "ck_scene_media_ready_has_asset",
        "ck_scene_media_ready_has_source",
    },
}
EXPECTED_INDEXES = {
    "moderation_events": {
        "ix_moderation_events_user_id_created_at",
        "ix_moderation_events_subject_type_subject_id_created_at",
        "ix_moderation_events_check_type_decision_created_at",
        "ix_moderation_events_job_id",
        "ix_moderation_events_created_at",
    },
    "safety_reviews": {
        "ix_safety_reviews_status_created_at",
        "ix_safety_reviews_user_id_created_at",
        "ix_safety_reviews_reviewer_id",
        "ix_safety_reviews_job_id",
        "ix_safety_reviews_legal_hold_until",
        "ix_safety_reviews_resolved_at",
    },
    "brand_fonts": set[str](),
    "brand_profiles": {
        "ix_brand_profiles_user_id_default",
        "ix_brand_profiles_user_id_created_at_id",
        "ix_brand_profiles_logo_asset_id",
        "ix_brand_profiles_heading_font",
        "ix_brand_profiles_body_font",
    },
    "scene_media": {
        "ix_scene_media_user_id",
        "ix_scene_media_asset_id",
        "ix_scene_media_sequence_asset_id",
    },
}
EXPECTED_PARTIAL_INDEXES = {
    "ix_safety_reviews_legal_hold_until": "legal_hold_until IS NOT NULL",
    "ix_safety_reviews_resolved_at": "resolved_at IS NOT NULL",
    "ix_brand_profiles_user_id_default": "is_default",
}
EXPECTED_DELETE_ACTIONS = {
    "fk_moderation_events_user_id_users": "CASCADE",
    "fk_moderation_events_job_id_jobs": "SET NULL",
    "fk_safety_reviews_event_id_moderation_events": "CASCADE",
    "fk_safety_reviews_user_id_users": "RESTRICT",
    "fk_safety_reviews_job_id_jobs": "SET NULL",
    "fk_safety_reviews_reviewer_id_users": "SET NULL",
    "fk_brand_profiles_user_id_users": "CASCADE",
    "fk_brand_profiles_heading_font_brand_fonts": "RESTRICT",
    "fk_brand_profiles_body_font_brand_fonts": "RESTRICT",
    "fk_brand_profiles_logo_asset_id_assets": "SET NULL",
    "fk_scene_media_scene_id_scenes": "CASCADE",
    "fk_scene_media_user_id_users": "CASCADE",
    "fk_scene_media_asset_id_assets": "NO ACTION",
    "fk_scene_media_sequence_asset_id_assets": "NO ACTION",
    "fk_assets_moderation_event_id_moderation_events": "SET NULL",
    "fk_jobs_brand_profile_id_brand_profiles": "SET NULL",
}


@pytest.fixture
def connection(migrated_database_url: str) -> Iterator[Connection]:
    engine = create_engine(with_driver(migrated_database_url, PSYCOPG_SCHEME))
    with engine.connect() as opened:
        transaction = opened.begin()
        yield opened
        transaction.rollback()
    engine.dispose()


def make_event(connection: Connection, user_id: UUID | None = None, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "user_id": user_id,
        "subject_type": "query",
        "check_type": "moderation",
        "provider": "openai",
        "model": "omni-moderation-2024-09-26",
        "decision": "allow",
        "content_sha256": digest("event"),
    }
    return insert(connection, "moderation_events", **{**values, **overrides})


def make_review(connection: Connection, event_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {"event_id": event_id, "subject_type": "query"}
    return insert(connection, "safety_reviews", **{**values, **overrides})


def make_font(connection: Connection, key: str | None = None, **overrides: Any) -> str:
    font_key = key or f"font-{token()[:12]}"
    values: dict[str, Any] = {
        "key": font_key,
        "family": "Inter",
        "category": "sans",
        "scripts": ["latin"],
        "weights": [400, 700],
        "license_name": "SIL Open Font License 1.1",
        "license_url": "https://openfontlicense.org/open-font-license-official-text/",
        "upstream_url": "https://github.com/rsms/inter",
        "source_package": "@fontsource-variable/inter",
        "source_version": "5.3.0",
    }
    connection.execute(sa.insert(metadata.tables["brand_fonts"]).values(**{**values, **overrides}))
    return font_key


def make_profile(connection: Connection, user_id: UUID, font: str, **overrides: Any) -> UUID:
    values: dict[str, Any] = {
        "user_id": user_id,
        "name": f"Brand {token()[:8]}",
        "palette": PALETTE,
        "heading_font": font,
        "body_font": font,
    }
    return insert(connection, "brand_profiles", **{**values, **overrides})


def make_scene_for(connection: Connection, user_id: UUID) -> UUID:
    return make_scene(connection, make_storyboard(connection, make_job(connection, user_id)))


def make_scene_media(connection: Connection, scene_id: UUID, user_id: UUID, **overrides: Any) -> UUID:
    values: dict[str, Any] = {"scene_id": scene_id, "user_id": user_id, "request_key": "skyline", "role": "photo"}
    return insert(connection, "scene_media", **{**values, **overrides})


def check_deferred_constraints(connection: Connection) -> None:
    connection.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))


def delete_asset_now(connection: Connection, asset_id: UUID) -> None:
    connection.execute(text("DELETE FROM assets WHERE id = :id"), {"id": asset_id})
    check_deferred_constraints(connection)


@pytest.mark.parametrize("table", sorted(EXPECTED_CONSTRAINTS))
def test_every_constraint_of_the_phase_13_tables_exists_with_its_documented_name(
    connection: Connection, table: str
) -> None:
    assert constraint_names(connection, table) == EXPECTED_CONSTRAINTS[table]


@pytest.mark.parametrize("table", sorted(EXPECTED_INDEXES))
def test_every_index_of_the_phase_13_tables_exists_with_its_documented_name(connection: Connection, table: str) -> None:
    assert index_names(connection, table) == EXPECTED_INDEXES[table]


@pytest.mark.parametrize(("name", "predicate"), sorted(EXPECTED_PARTIAL_INDEXES.items()))
def test_partial_indexes_carry_their_predicates(connection: Connection, name: str, predicate: str) -> None:
    assert predicate in index_definition(connection, name)


def test_every_phase_13_foreign_key_chooses_its_delete_action(connection: Connection) -> None:
    actions = delete_actions(connection)

    assert {name: actions[name] for name in EXPECTED_DELETE_ACTIONS} == EXPECTED_DELETE_ACTIONS


def test_the_phase_13_permissions_are_seeded_and_only_review_and_fonts_go_to_admins(connection: Connection) -> None:
    keys = set(
        connection.execute(
            text("SELECT key FROM permissions WHERE key = ANY(:keys)"), {"keys": sorted(SAFETY_PERMISSION_KEYS)}
        ).scalars()
    )
    admin = set(
        connection.execute(
            text(
                "SELECT permissions.key FROM role_permissions "
                "JOIN roles ON roles.id = role_permissions.role_id "
                "JOIN permissions ON permissions.id = role_permissions.permission_id "
                "WHERE roles.key = 'admin' AND permissions.key = ANY(:keys)"
            ),
            {"keys": sorted(SAFETY_PERMISSION_KEYS)},
        ).scalars()
    )

    assert keys == SAFETY_PERMISSION_KEYS
    assert SAFETY_PERMISSION_KEYS <= PERMISSION_KEYS
    assert admin == ADMIN_SAFETY_KEYS


def test_a_moderation_event_has_safe_defaults(connection: Connection) -> None:
    event_id = make_event(connection, make_user(connection))

    assert column_value(connection, "moderation_events", event_id, "category_scores") == {}
    assert column_value(connection, "moderation_events", event_id, "created_at") is not None


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"subject_type": "tweet"}, "ck_moderation_events_subject_type"),
        ({"check_type": "spam"}, "ck_moderation_events_check_type"),
        ({"provider": "OpenAI"}, "ck_moderation_events_provider_format"),
        ({"model": "m" * 101}, "ck_moderation_events_model_length"),
        ({"decision": "maybe"}, "ck_moderation_events_decision"),
        ({"reason_code": "Bad Code"}, "ck_moderation_events_reason_code_format"),
        ({"top_category": "c" * 65}, "ck_moderation_events_top_category_length"),
        ({"category_scores": []}, "ck_moderation_events_category_scores_object"),
        ({"content_sha256": b"short"}, "ck_moderation_events_content_sha256_length"),
        ({"excerpt": "e" * 201}, "ck_moderation_events_excerpt_length"),
        ({"check_type": "child_safety", "excerpt": "never"}, "ck_moderation_events_excerpt_text_checks"),
        ({"check_type": "malware", "excerpt": "never"}, "ck_moderation_events_excerpt_text_checks"),
        ({"request_id": "r" * 129}, "ck_moderation_events_request_id_length"),
        ({"latency_ms": -1}, "ck_moderation_events_latency_non_negative"),
    ],
)
def test_moderation_event_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_event(connection, **overrides)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE moderation_events SET decision = 'block' WHERE id = :id",
        "DELETE FROM moderation_events WHERE id = :id",
    ],
)
def test_moderation_events_are_append_only(connection: Connection, statement: str) -> None:
    event_id = make_event(connection)

    with rejected(connection, "append-only"):
        connection.execute(text(statement), {"id": event_id})


def test_moderation_events_allow_the_retention_purge_and_referential_actions(connection: Connection) -> None:
    user_id = make_user(connection)
    job_id = make_job(connection, user_id)
    purged = make_event(connection)
    with_job = make_event(connection, job_id=job_id)
    owned = make_event(connection, make_user(connection))
    owner = column_value(connection, "moderation_events", owned, "user_id")

    with connection.begin_nested():
        connection.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        connection.execute(text("DELETE FROM moderation_events WHERE id = :id"), {"id": purged})
    connection.execute(text("DELETE FROM jobs WHERE id = :id"), {"id": job_id})
    delete_user(connection, owner)

    assert count(connection, "moderation_events", purged) == 0
    assert column_value(connection, "moderation_events", with_job, "job_id") is None
    assert count(connection, "moderation_events", owned) == 0


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"subject_type": "tweet"}, "ck_safety_reviews_subject_type"),
        ({"status": "pending", "resolved_at": NOW}, "ck_safety_reviews_status"),
        ({"status": "approved"}, "ck_safety_reviews_resolution_consistent"),
        ({"resolved_at": NOW}, "ck_safety_reviews_resolution_consistent"),
        ({"legal_hold_until": NOW + timedelta(days=180)}, "ck_safety_reviews_legal_hold_restricted"),
        ({"notes": ""}, "ck_safety_reviews_notes_length"),
    ],
)
def test_safety_review_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    event_id = make_event(connection, decision="review")

    with rejected(connection, constraint):
        make_review(connection, event_id, **overrides)


def test_a_review_is_resolved_once_and_a_reviewer_needs_a_resolution(connection: Connection) -> None:
    reviewer = make_user(connection)
    event_id = make_event(connection, decision="review")
    review_id = make_review(connection, event_id)

    with rejected(connection, "ck_safety_reviews_reviewer_consistent"):
        update(connection, "safety_reviews", review_id, reviewer_id=reviewer)
    update(connection, "safety_reviews", review_id, status="approved", resolved_at=NOW, reviewer_id=reviewer)
    with rejected(connection, "uq_safety_reviews_event_id"):
        make_review(connection, event_id)

    delete_user(connection, reviewer)

    assert column_value(connection, "safety_reviews", review_id, "reviewer_id") is None
    assert column_value(connection, "safety_reviews", review_id, "status") == "approved"


def test_a_restricted_review_holds_child_safety_evidence(connection: Connection) -> None:
    user_id = make_user(connection)
    event_id = make_event(connection, user_id, check_type="child_safety", provider="fake", decision="block")

    review_id = make_review(
        connection,
        event_id,
        user_id=user_id,
        subject_type="avatar",
        is_restricted=True,
        legal_hold_until=NOW + timedelta(days=180),
    )

    assert column_value(connection, "safety_reviews", review_id, "is_restricted") is True


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"key": "Inter"}, "ck_brand_fonts_key_format"),
        ({"family": "Inter;}"}, "ck_brand_fonts_family_format"),
        ({"category": "script"}, "ck_brand_fonts_category"),
        ({"scripts": []}, "ck_brand_fonts_scripts_valid"),
        ({"scripts": ["latin", "cyrillic"]}, "ck_brand_fonts_scripts_valid"),
        ({"weights": []}, "ck_brand_fonts_weights_valid"),
        ({"weights": [450]}, "ck_brand_fonts_weights_valid"),
        ({"license_url": "http://example.com/license"}, "ck_brand_fonts_license_recorded"),
        ({"upstream_url": "ftp://example.com"}, "ck_brand_fonts_upstream_url_format"),
        ({"source_version": ""}, "ck_brand_fonts_source_recorded"),
        ({"reserved_font_name": ""}, "ck_brand_fonts_reserved_font_name_length"),
        ({"sort_order": -1}, "ck_brand_fonts_sort_order_non_negative"),
    ],
)
def test_brand_font_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    with rejected(connection, constraint):
        make_font(connection, **overrides)


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"name": ""}, "ck_brand_profiles_name_length"),
        ({"niche": "n" * 121}, "ck_brand_profiles_niche_length"),
        ({"audience": ""}, "ck_brand_profiles_audience_length"),
        ({"tone_preset": "sarcastic"}, "ck_brand_profiles_tone_preset"),
        ({"tone_notes": "t" * 501}, "ck_brand_profiles_tone_notes_length"),
        ({"language": "english"}, "ck_brand_profiles_language_format"),
        ({"palette": []}, "ck_brand_profiles_palette_object"),
        ({"intro": []}, "ck_brand_profiles_intro_object"),
        ({"end_card": "card"}, "ck_brand_profiles_end_card_object"),
        ({"default_hashtags": ["tag"] * 31}, "ck_brand_profiles_default_hashtags_size"),
        ({"banned_words": ["word"] * 201}, "ck_brand_profiles_banned_words_size"),
        ({"pronunciations": {}}, "ck_brand_profiles_pronunciations_array"),
        ({"pronunciations": [{"term": "x", "spokenAs": "y"}] * 201}, "ck_brand_profiles_pronunciations_array"),
    ],
)
def test_brand_profile_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    font = make_font(connection)

    with rejected(connection, constraint):
        make_profile(connection, make_user(connection), font, **overrides)


def test_a_new_profile_has_safe_defaults(connection: Connection) -> None:
    profile_id = make_profile(connection, make_user(connection), make_font(connection))

    assert column_value(connection, "brand_profiles", profile_id, "tone_preset") == "friendly"
    assert column_value(connection, "brand_profiles", profile_id, "language") == "en"
    assert column_value(connection, "brand_profiles", profile_id, "pronunciations") == []
    assert column_value(connection, "brand_profiles", profile_id, "intro") == {}
    assert column_value(connection, "brand_profiles", profile_id, "is_default") is False


def test_a_user_has_at_most_one_default_profile_and_unique_names(connection: Connection) -> None:
    font = make_font(connection)
    user_id = make_user(connection)
    other_id = make_user(connection)
    make_profile(connection, user_id, font, is_default=True, name="Main")
    make_profile(connection, user_id, font, name="Second")
    make_profile(connection, other_id, font, is_default=True, name="Main")

    with rejected(connection, "ix_brand_profiles_user_id_default"):
        make_profile(connection, user_id, font, is_default=True)
    with rejected(connection, "uq_brand_profiles_user_id_name"):
        make_profile(connection, user_id, font, name="Second")


def test_a_font_in_use_cannot_be_deleted(connection: Connection) -> None:
    font = make_font(connection)
    make_profile(connection, make_user(connection), font)

    with rejected(connection, r"fk_brand_profiles_(heading|body)_font_brand_fonts"):
        connection.execute(text("DELETE FROM brand_fonts WHERE key = :key"), {"key": font})


def test_removing_a_logo_or_a_profile_keeps_the_profile_and_the_videos(connection: Connection) -> None:
    user_id = make_user(connection)
    logo = make_asset(connection, user_id, kind="logo", storage_key=f"brand/u/{user_id}/{token()}/logo-primary.png")
    profile_id = make_profile(connection, user_id, make_font(connection), logo_asset_id=logo)
    job_id = make_job(connection, user_id, brand_profile_id=profile_id)

    connection.execute(text("DELETE FROM assets WHERE id = :id"), {"id": logo})
    assert column_value(connection, "brand_profiles", profile_id, "logo_asset_id") is None

    connection.execute(text("DELETE FROM brand_profiles WHERE id = :id"), {"id": profile_id})
    assert column_value(connection, "jobs", job_id, "brand_profile_id") is None


def test_deleting_a_user_removes_their_profiles(connection: Connection) -> None:
    user_id = make_user(connection)
    profile_id = make_profile(connection, user_id, make_font(connection))

    delete_user(connection, user_id)

    assert count(connection, "brand_profiles", profile_id) == 0


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"request_key": "Skyline"}, "ck_scene_media_request_key_format"),
        ({"role": "logo"}, "ck_scene_media_role"),
        ({"source": "scraped"}, "ck_scene_media_source"),
        ({"status": "done"}, "ck_scene_media_status"),
        ({"variants": []}, "ck_scene_media_variants_object"),
        ({"attempts": 6}, "ck_scene_media_attempts_range"),
        ({"failure_code": "Bad"}, "ck_scene_media_failure_code_format"),
        ({"status": "ready", "source": "stock"}, "ck_scene_media_ready_has_asset"),
    ],
)
def test_scene_media_checks(connection: Connection, overrides: dict[str, Any], constraint: str) -> None:
    user_id = make_user(connection)

    with rejected(connection, constraint):
        make_scene_media(connection, make_scene_for(connection, user_id), user_id, **overrides)


def test_ready_scene_media_names_its_source_and_requests_are_unique_per_scene(connection: Connection) -> None:
    user_id = make_user(connection)
    scene_id = make_scene_for(connection, user_id)
    asset_id = make_asset(connection, user_id, kind="scene_image")

    with rejected(connection, "ck_scene_media_ready_has_source"):
        make_scene_media(connection, scene_id, user_id, status="ready", asset_id=asset_id)
    make_scene_media(connection, scene_id, user_id, status="ready", source="generated", asset_id=asset_id)
    with rejected(connection, "uq_scene_media_scene_id_request_key"):
        make_scene_media(connection, scene_id, user_id)


def test_a_used_scene_asset_cannot_be_deleted_on_its_own(connection: Connection) -> None:
    user_id = make_user(connection)
    asset_id = make_asset(connection, user_id, kind="scene_sequence")
    make_scene_media(
        connection,
        make_scene_for(connection, user_id),
        user_id,
        status="ready",
        source="stock",
        sequence_asset_id=asset_id,
    )

    with rejected(connection, "fk_scene_media_sequence_asset_id_assets"):
        delete_asset_now(connection, asset_id)


def test_deleting_a_user_removes_their_scene_media_and_its_assets_together(connection: Connection) -> None:
    user_id = make_user(connection)
    asset_id = make_asset(connection, user_id, kind="scene_image")
    media_id = make_scene_media(
        connection, make_scene_for(connection, user_id), user_id, status="ready", source="generated", asset_id=asset_id
    )

    with connection.begin_nested():
        delete_user(connection, user_id)
        check_deferred_constraints(connection)

    assert count(connection, "scene_media", media_id) == 0
    assert count(connection, "assets", asset_id) == 0


def test_a_cleared_moderation_event_reference_survives_the_event_purge(connection: Connection) -> None:
    user_id = make_user(connection)
    event_id = make_event(connection, user_id, subject_type="scene_image", decision="allow")
    asset_id = make_asset(
        connection,
        user_id,
        kind="scene_image",
        provenance_source="stock",
        provenance={"source": "stock", "provider": "pexels"},
        moderation_event_id=event_id,
    )

    with connection.begin_nested():
        connection.execute(text("SET LOCAL motionile.allow_purge = 'on'"))
        connection.execute(text("DELETE FROM moderation_events WHERE id = :id"), {"id": event_id})

    assert column_value(connection, "assets", asset_id, "moderation_event_id") is None
    assert column_value(connection, "assets", asset_id, "provenance_source") == "stock"


def test_held_jobs_and_disclosures_are_stored(connection: Connection) -> None:
    user_id = make_user(connection)
    held = make_job(connection, user_id, status="held")
    disclosed = make_job(connection, user_id, status="completed", completed_at=NOW, ai_disclosure="realistic_synthetic")

    assert column_value(connection, "jobs", held, "status") == "held"
    assert column_value(connection, "jobs", held, "ai_disclosure") is None
    assert column_value(connection, "jobs", disclosed, "ai_disclosure") == "realistic_synthetic"


@pytest.mark.parametrize("layer", ["style", "visual", "domain", "format"])
def test_every_skill_layer_is_accepted(connection: Connection, layer: str) -> None:
    skill_id = insert(
        connection,
        "skills",
        slug=f"skill-{token()[:8]}",
        name="Promo ad",
        description="A promotional video format.",
        layer=layer,
        visibility="system",
        status="active",
    )

    assert column_value(connection, "skills", skill_id, "layer") == layer
