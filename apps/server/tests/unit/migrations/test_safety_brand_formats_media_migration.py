import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, cast
from uuid import UUID

import pytest
import sqlalchemy as sa
from sqlalchemy.sql.schema import SchemaItem

from motionile.engine.ai.job_options import JobStatus
from motionile.engine.brand import TONE_PRESETS
from motionile.engine.provenance import DisclosureMethod
from motionile.engine.safety import TEXT_EXCERPT_CHECKS, CheckType, Decision, SubjectType
from motionile.models import metadata
from motionile.modules.access import PERMISSIONS
from motionile.modules.media.domain import AssetKind

VERSIONS = Path(__file__).resolve().parents[3] / "migrations" / "versions"
MIGRATION = VERSIONS / "20261105_0011_safety_brand_formats_media.py"
PREVIOUS = VERSIONS / "20261104_0010_mcp_trust_launch.py"
NEW_TABLES = ("moderation_events", "safety_reviews", "brand_fonts", "brand_profiles", "scene_media")
MUTABLE_TABLES = tuple(table for table in NEW_TABLES if table != "moderation_events")
SAFETY_PERMISSION_KEYS = ("safety.review", "safety.settings", "brand.fonts.manage")
ADMIN_PERMISSION_KEYS = ("safety.review", "brand.fonts.manage")
EXPANDED_COLUMNS = {
    "assets": {"provenance_source", "provenance", "moderation_event_id"},
    "renditions": {"c2pa_status", "c2pa_trust", "c2pa_manifest_sha256", "c2pa_signed_at"},
    "jobs": {"ai_disclosure", "brand_profile_id"},
    "publication_targets": {"ai_disclosure_required", "ai_disclosure_applied", "ai_disclosure_method"},
}
ADDED_CHECKS = {
    "assets": {"ck_assets_provenance_source", "ck_assets_provenance_object", "ck_assets_provenance_has_source"},
    "renditions": {
        "ck_renditions_c2pa_status",
        "ck_renditions_c2pa_trust",
        "ck_renditions_c2pa_manifest_sha256_length",
        "ck_renditions_c2pa_verified_consistent",
    },
    "jobs": {"ck_jobs_ai_disclosure"},
    "publication_targets": {
        "ck_publication_targets_ai_disclosure_method",
        "ck_publication_targets_ai_disclosure_required_applied",
        "ck_publication_targets_ai_disclosure_method_consistent",
    },
}
WIDENED_CHECKS = (
    ("assets", "ck_assets_kind"),
    ("jobs", "ck_jobs_status"),
    ("skills", "ck_skills_layer"),
    ("skill_versions", "ck_skill_versions_layer"),
)
ADDED_FOREIGN_KEYS = {
    "fk_assets_moderation_event_id_moderation_events": (
        "assets",
        "moderation_events",
        ["moderation_event_id"],
        "SET NULL",
    ),
    "fk_jobs_brand_profile_id_brand_profiles": ("jobs", "brand_profiles", ["brand_profile_id"], "SET NULL"),
}
ADDED_INDEXES = {("assets", "ix_assets_moderation_event_id"), ("jobs", "ix_jobs_brand_profile_id")}
EXPECTED_DELETE_ACTIONS = {
    "fk_moderation_events_user_id_users": "CASCADE",
    "fk_moderation_events_job_id_jobs": "SET NULL",
    "fk_safety_reviews_event_id_moderation_events": "CASCADE",
    "fk_safety_reviews_user_id_users": "CASCADE",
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
}
STATUS_COLUMNS = (
    ("moderation_events", "subject_type"),
    ("moderation_events", "check_type"),
    ("moderation_events", "decision"),
    ("safety_reviews", "subject_type"),
    ("safety_reviews", "status"),
    ("brand_fonts", "category"),
    ("brand_profiles", "tone_preset"),
    ("scene_media", "role"),
    ("scene_media", "status"),
)
GUARDED_CONDITIONS = (
    "check_type = 'child_safety'",
    "legal_hold_until IS NOT NULL",
    "status = 'held'",
    "layer = 'format'",
    "kind IN ('logo', 'scene_image', 'scene_sequence', 'media_original')",
)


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
        self.columns: dict[str, list[sa.Column[Any]]] = {}
        self.checks: list[tuple[str, str, str]] = []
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

    def add_column(self, table: str, column: sa.Column[Any]) -> None:
        self.columns.setdefault(table, []).append(column)
        self.calls.append(("add_column", (table, column.name)))

    def create_check_constraint(self, name: str, table: str, condition: str) -> None:
        self.checks.append((name, table, condition))
        self.calls.append(("create_check_constraint", (name, table)))

    def create_foreign_key(self, *arguments: object, **options: object) -> None:
        self.calls.append(("create_foreign_key", (*arguments, options)))

    def drop_constraint(self, name: str, table: str, **options: object) -> None:
        self.calls.append(("drop_constraint", (name, table, options)))

    def drop_index(self, name: str, **options: object) -> None:
        self.calls.append(("drop_index", (name, options)))

    def drop_column(self, table: str, column: str) -> None:
        self.calls.append(("drop_column", (table, column)))

    def drop_table(self, name: str) -> None:
        self.calls.append(("drop_table", (name,)))

    def bulk_insert(self, table: sa.TableClause, rows: list[dict[str, object]]) -> None:
        self.calls.append(("bulk_insert", (table.name, rows)))

    def execute(self, statement: str) -> None:
        self.calls.append(("execute", (statement,)))


@pytest.fixture
def migration() -> ModuleType:
    return load(MIGRATION, "migration_0011")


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


def constraint_names(table: sa.Table) -> set[str]:
    return {str(item.name) for item in table.constraints if item.name is not None}


def check_conditions(table: sa.Table) -> dict[str, str]:
    return {str(item.name): str(item.sqltext) for item in table.constraints if isinstance(item, sa.CheckConstraint)}


def call_arguments(recorder: RecordingOp, kind: str) -> list[tuple[object, ...]]:
    return [arguments for name, arguments in recorder.calls if name == kind]


def recorded_check(recorder: RecordingOp, table: str, name: str) -> str:
    return next(condition for check, owner, condition in recorder.checks if check == name and owner == table)


def test_the_revision_follows_the_launch_revision(migration: ModuleType) -> None:
    assert migration.revision == "0011"
    assert migration.down_revision == "0010"
    assert callable(migration.upgrade)
    assert callable(migration.downgrade)


def test_the_new_tables_are_created_in_dependency_order(upgraded: RecordingOp) -> None:
    created = [arguments[0] for arguments in call_arguments(upgraded, "create_table")]

    assert created == list(NEW_TABLES)


@pytest.mark.parametrize("table", NEW_TABLES)
def test_the_migrated_constraints_match_the_models(upgraded: RecordingOp, table: str) -> None:
    assert constraint_names(upgraded.metadata.tables[table]) == constraint_names(metadata.tables[table])


@pytest.mark.parametrize("table", NEW_TABLES)
def test_the_migrated_columns_match_the_models(upgraded: RecordingOp, table: str) -> None:
    migrated = upgraded.metadata.tables[table]
    modeled = metadata.tables[table]

    assert {column.name for column in migrated.columns} == {column.name for column in modeled.columns}
    for column in modeled.columns:
        counterpart = migrated.columns[column.name]
        assert counterpart.nullable == column.nullable, column.name
        assert counterpart.primary_key == column.primary_key, column.name
        assert (counterpart.server_default is None) == (column.server_default is None), column.name
        assert type(counterpart.type) is type(column.type), column.name


@pytest.mark.parametrize("table", NEW_TABLES)
def test_the_migrated_check_conditions_match_the_models(upgraded: RecordingOp, table: str) -> None:
    assert check_conditions(upgraded.metadata.tables[table]) == check_conditions(metadata.tables[table])


def index_predicate(index: sa.Index) -> str:
    where = index.dialect_options["postgresql"]["where"]
    return "" if where is None else str(where)


def modeled_indexes(tables: tuple[str, ...]) -> dict[tuple[str, str], tuple[tuple[str, ...], bool, str]]:
    return {
        (table, str(index.name)): (
            tuple(column.name for column in index.columns),
            bool(index.unique),
            index_predicate(index),
        )
        for table in tables
        for index in metadata.tables[table].indexes
    }


def test_the_migrated_indexes_match_the_models(upgraded: RecordingOp) -> None:
    migrated = {
        (table, name): (tuple(columns), options.get("unique", False), str(options.get("postgresql_where", "")))
        for name, table, columns, options in upgraded.indexes
    }
    expected = modeled_indexes(NEW_TABLES)
    modeled_existing = modeled_indexes(("assets", "jobs"))
    expected |= {key: modeled_existing[key] for key in ADDED_INDEXES}

    assert migrated == expected


def test_one_default_profile_per_user_is_a_partial_unique_index(upgraded: RecordingOp) -> None:
    index = next(item for item in upgraded.indexes if item[0] == "ix_brand_profiles_user_id_default")

    assert index[2] == ["user_id"]
    assert index[3]["unique"] is True
    assert str(index[3]["postgresql_where"]) == "is_default"


@pytest.mark.parametrize("table", NEW_TABLES)
def test_every_foreign_key_chooses_its_delete_action_and_is_indexed(upgraded: RecordingOp, table: str) -> None:
    migrated = upgraded.metadata.tables[table]
    indexed_leading = {columns[0] for _, indexed_table, columns, _ in upgraded.indexes if indexed_table == table}
    indexed_leading |= {
        item.columns.keys()[0] for item in migrated.constraints if isinstance(item, sa.UniqueConstraint)
    }
    indexed_leading |= {column.name for column in migrated.primary_key.columns.values()}
    for item in migrated.constraints:
        if isinstance(item, sa.ForeignKeyConstraint):
            assert item.ondelete in {"CASCADE", "RESTRICT", "SET NULL", "NO ACTION"}, item.name
            assert item.columns.keys()[0] in indexed_leading, item.name


DELETE_ACTIONS_CHANGED_BY_OWNER_ONLY_PURGES = {
    "fk_safety_reviews_user_id_users": "RESTRICT",
}


def test_the_delete_actions_follow_the_blueprint(upgraded: RecordingOp) -> None:
    actions = {
        str(item.name): item.ondelete
        for table in NEW_TABLES
        for item in upgraded.metadata.tables[table].constraints
        if isinstance(item, sa.ForeignKeyConstraint)
    }
    modeled = {
        str(item.name): item.ondelete
        for table in NEW_TABLES
        for item in metadata.tables[table].constraints
        if isinstance(item, sa.ForeignKeyConstraint)
    }

    assert actions == EXPECTED_DELETE_ACTIONS
    assert modeled == EXPECTED_DELETE_ACTIONS | DELETE_ACTIONS_CHANGED_BY_OWNER_ONLY_PURGES


@pytest.mark.parametrize("name", ["fk_scene_media_asset_id_assets", "fk_scene_media_sequence_asset_id_assets"])
def test_scene_media_asset_references_are_checked_at_commit(upgraded: RecordingOp, name: str) -> None:
    def deferral(table: sa.Table) -> tuple[bool | None, str | None]:
        item = next(item for item in table.constraints if item.name == name)
        assert isinstance(item, sa.ForeignKeyConstraint)
        return item.deferrable, item.initially

    assert deferral(upgraded.metadata.tables["scene_media"]) == (True, "DEFERRED")
    assert deferral(metadata.tables["scene_media"]) == (True, "DEFERRED")


@pytest.mark.parametrize("table", MUTABLE_TABLES)
def test_every_mutable_table_has_utc_timestamps(upgraded: RecordingOp, table: str) -> None:
    for name in ("created_at", "updated_at"):
        column = upgraded.metadata.tables[table].columns[name]
        assert isinstance(column.type, sa.DateTime)
        assert column.type.timezone
        assert not column.nullable


def test_the_safety_log_is_append_only_with_a_creation_time_only(upgraded: RecordingOp) -> None:
    events = upgraded.metadata.tables["moderation_events"]
    positions = {(name, str(arguments[0])): position for position, (name, arguments) in enumerate(upgraded.calls)}
    trigger = next(
        statement
        for name, statement in positions
        if name == "execute" and "trg_moderation_events_append_only" in statement
    )

    assert "updated_at" not in events.columns
    assert "updated_at" not in metadata.tables["moderation_events"].columns
    assert "BEFORE UPDATE OR DELETE ON moderation_events" in trigger
    assert "forbid_append_only_mutation()" in trigger
    assert positions["execute", trigger] > positions["create_table", "moderation_events"]


def test_the_brand_font_library_is_keyed_by_its_slug(upgraded: RecordingOp) -> None:
    fonts = upgraded.metadata.tables["brand_fonts"]

    assert [column.name for column in fonts.primary_key.columns] == ["key"]
    assert "id" not in fonts.columns


@pytest.mark.parametrize(("table", "column"), STATUS_COLUMNS)
def test_statuses_are_text_columns_guarded_by_check_constraints(upgraded: RecordingOp, table: str, column: str) -> None:
    migrated = upgraded.metadata.tables[table]

    assert isinstance(migrated.columns[column].type, sa.Text)
    assert any(
        isinstance(item, sa.CheckConstraint) and column in str(item.sqltext) and " IN (" in str(item.sqltext)
        for item in migrated.constraints
    )


def test_the_migration_vocabularies_match_the_contract_types(migration: ModuleType) -> None:
    assert tuple(subject.value for subject in SubjectType) == migration.SUBJECT_TYPES
    assert len(migration.SUBJECT_TYPES) == 32
    assert tuple(check.value for check in CheckType) == migration.CHECK_TYPES
    assert tuple(decision.value for decision in Decision) == migration.DECISIONS
    assert set(migration.EXCERPT_CHECK_TYPES) == {check.value for check in TEXT_EXCERPT_CHECKS}
    assert migration.TONE_PRESETS == TONE_PRESETS
    assert tuple(status.value for status in JobStatus) == migration.JOB_STATUSES
    assert tuple(method.value for method in DisclosureMethod) == migration.DISCLOSURE_METHODS
    assert (*migration.EARLIER_ASSET_KINDS, *migration.NEW_ASSET_KINDS) == tuple(kind.value for kind in AssetKind)


@pytest.mark.parametrize("table", sorted(EXPANDED_COLUMNS))
def test_the_added_columns_match_the_models(upgraded: RecordingOp, table: str) -> None:
    added = {column.name: column for column in upgraded.columns[table]}
    modeled = metadata.tables[table]

    assert set(added) == EXPANDED_COLUMNS[table]
    for name, column in added.items():
        counterpart = modeled.columns[name]
        assert column.nullable == counterpart.nullable, name
        assert (column.server_default is None) == (counterpart.server_default is None), name
        assert type(column.type) is type(counterpart.type), name
        assert column.nullable or column.server_default is not None, name


@pytest.mark.parametrize("table", sorted(ADDED_CHECKS))
def test_the_added_checks_match_the_models(upgraded: RecordingOp, table: str) -> None:
    added = {name: condition for name, owner, condition in upgraded.checks if owner == table}
    expected = ADDED_CHECKS[table] | {name for owner, name in WIDENED_CHECKS if owner == table}

    assert set(added) == expected
    assert added == {name: check_conditions(metadata.tables[table])[name] for name in added}


@pytest.mark.parametrize(("table", "name"), WIDENED_CHECKS)
def test_each_widened_check_is_replaced_by_the_modeled_condition(upgraded: RecordingOp, table: str, name: str) -> None:
    dropped = [arguments for arguments in call_arguments(upgraded, "drop_constraint") if arguments[0] == name]

    assert dropped == [(name, table, {"type_": "check"})]
    assert recorded_check(upgraded, table, name) == check_conditions(metadata.tables[table])[name]


def test_the_widened_checks_add_only_the_new_values(migration: ModuleType, upgraded: RecordingOp) -> None:
    kinds = recorded_check(upgraded, "assets", "ck_assets_kind")
    statuses = recorded_check(upgraded, "jobs", "ck_jobs_status")
    layers = recorded_check(upgraded, "skills", "ck_skills_layer")

    assert all(f"'{kind}'" in kinds for kind in (*migration.EARLIER_ASSET_KINDS, *migration.NEW_ASSET_KINDS))
    assert all(f"'{status}'" in statuses for status in migration.EARLIER_JOB_STATUSES)
    assert "'held'" in statuses
    assert layers == "layer IN ('style', 'visual', 'domain', 'format')"


def test_the_added_foreign_keys_are_indexed_and_follow_the_blueprint(upgraded: RecordingOp) -> None:
    created = {str(arguments[0]): arguments for arguments in call_arguments(upgraded, "create_foreign_key")}
    indexed = {(table, columns[0]) for _, table, columns, _ in upgraded.indexes}

    assert set(created) == set(ADDED_FOREIGN_KEYS)
    for name, (table, referred, columns, action) in ADDED_FOREIGN_KEYS.items():
        assert created[name][1:6] == (table, referred, columns, ["id"], {"ondelete": action})
        assert (table, columns[0]) in indexed
        modeled = next(item for item in metadata.tables[table].constraints if item.name == name)
        assert isinstance(modeled, sa.ForeignKeyConstraint)
        assert modeled.ondelete == action


def default_text(column: sa.Column[Any]) -> str:
    default = column.server_default
    assert isinstance(default, sa.DefaultClause)
    return default.arg.text if isinstance(default.arg, sa.TextClause) else str(default.arg)


def test_existing_rows_keep_a_valid_value_for_every_required_new_column(upgraded: RecordingOp) -> None:
    required = [
        (table, column.name, default_text(column))
        for table, columns in upgraded.columns.items()
        for column in columns
        if not column.nullable and column.server_default is not None
    ]

    assert sorted(required) == [
        ("publication_targets", "ai_disclosure_applied", "false"),
        ("publication_targets", "ai_disclosure_required", "false"),
        ("renditions", "c2pa_status", "'unsigned'"),
    ]


def test_the_permissions_are_seeded_after_the_schema_and_match_the_catalog(upgraded: RecordingOp) -> None:
    names = [name for name, _ in upgraded.calls]
    inserted = next(arguments for arguments in call_arguments(upgraded, "bulk_insert"))
    rows = cast("list[dict[str, object]]", inserted[1])
    catalog = {definition.key: definition.description for definition in PERMISSIONS}

    assert inserted[0] == "permissions"
    assert [row["key"] for row in rows] == list(SAFETY_PERMISSION_KEYS)
    assert all(catalog[str(row["key"])] == row["description"] for row in rows)
    schema_calls = {"create_table", "create_index", "add_column", "create_check_constraint", "create_foreign_key"}
    assert names.index("bulk_insert") > max(index for index, name in enumerate(names) if name in schema_calls)


def test_the_permission_ids_continue_after_the_launch_permissions(upgraded: RecordingOp) -> None:
    previous = load(PREVIOUS, "migration_0010")
    inserted = next(arguments for arguments in call_arguments(upgraded, "bulk_insert"))
    rows = cast("list[dict[str, object]]", inserted[1])
    first_free = previous.FIRST_LAUNCH_PERMISSION_INDEX + len(previous.LAUNCH_PERMISSIONS)

    assert first_free == 29
    assert [row["id"] for row in rows] == [
        UUID(f"0199eb00-0000-7000-8000-{index:012d}") for index in range(first_free, first_free + 3)
    ]


def test_admins_get_the_review_and_font_permissions_but_not_the_safety_settings(upgraded: RecordingOp) -> None:
    statements = [str(arguments[0]) for arguments in call_arguments(upgraded, "execute")]
    grant = next(statement for statement in statements if "role_permissions" in statement)

    assert "roles.key = 'admin'" in grant
    assert all(f"'{key}'" in grant for key in ADMIN_PERMISSION_KEYS)
    assert "'safety.settings'" not in grant
    assert "super_admin" not in grant


def test_the_downgrade_refuses_to_run_while_phase_13_evidence_or_values_exist(downgraded: RecordingOp) -> None:
    guard = str(downgraded.calls[0][1][0])

    assert downgraded.calls[0][0] == "execute"
    assert all(condition in guard for condition in GUARDED_CONDITIONS)
    assert guard.count("RAISE EXCEPTION") == len(GUARDED_CONDITIONS)
    assert "DELETE" not in guard.upper()
    assert "UPDATE" not in guard.upper()


def test_the_downgrade_restores_the_earlier_checks(migration: ModuleType, downgraded: RecordingOp) -> None:
    kinds = recorded_check(downgraded, "assets", "ck_assets_kind")
    statuses = recorded_check(downgraded, "jobs", "ck_jobs_status")

    assert all(f"'{kind}'" not in kinds for kind in migration.NEW_ASSET_KINDS)
    assert all(f"'{kind}'" in kinds for kind in migration.EARLIER_ASSET_KINDS)
    assert "'held'" not in statuses
    assert recorded_check(downgraded, "skills", "ck_skills_layer") == "layer IN ('style', 'visual', 'domain')"
    assert (
        recorded_check(downgraded, "skill_versions", "ck_skill_versions_layer")
        == "layer IN ('style', 'visual', 'domain')"
    )


def test_the_downgrade_undoes_everything_in_reverse_order(downgraded: RecordingOp) -> None:
    kinds = [(name, arguments[0]) for name, arguments in downgraded.calls]
    dropped_columns = {(arguments[0], arguments[1]) for arguments in call_arguments(downgraded, "drop_column")}
    dropped_constraints = {str(arguments[0]) for arguments in call_arguments(downgraded, "drop_constraint")}
    dropped_indexes = {str(arguments[0]) for arguments in call_arguments(downgraded, "drop_index")}
    executed = [str(arguments[0]) for arguments in call_arguments(downgraded, "execute")]
    positions = {entry: position for position, entry in enumerate(kinds)}

    assert kinds[1][0] == "execute"
    assert all(f"'{key}'" in str(kinds[1][1]) for key in SAFETY_PERMISSION_KEYS)
    assert dropped_columns == {(table, column) for table, columns in EXPANDED_COLUMNS.items() for column in columns}
    assert dropped_constraints == (
        set().union(*ADDED_CHECKS.values()) | set(ADDED_FOREIGN_KEYS) | {name for _, name in WIDENED_CHECKS}
    )
    assert dropped_indexes == {name for _, name in ADDED_INDEXES}
    assert any("DROP TRIGGER IF EXISTS trg_moderation_events_append_only" in statement for statement in executed)
    assert [argument for name, argument in kinds if name == "drop_table"] == list(reversed(NEW_TABLES))
    assert (
        positions["drop_constraint", "fk_assets_moderation_event_id_moderation_events"]
        < positions["drop_table", "moderation_events"]
    )
    assert (
        positions["drop_constraint", "fk_jobs_brand_profile_id_brand_profiles"]
        < positions["drop_table", "brand_profiles"]
    )
