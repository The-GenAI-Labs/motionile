import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

from motionile.modules.retention.rules import (
    ALLOWED_EVENT_RETENTION,
    BATCH_SIZE,
    DELETE_RULES,
    FLAGGED_EVENT_RETENTION,
    JOB_EVENT_RETENTION,
    RESOLVED_REVIEW_RETENTION,
    OwnerPurgeRule,
)
from motionile.modules.users.consent_repository import PURGE_CONSENTS
from motionile.modules.users.tasks import PURGE_RETENTION, UNVERIFIED_RETENTION

VERSIONS = Path(__file__).resolve().parents[3] / "migrations" / "versions"
MIGRATION = VERSIONS / "20261116_0016_owner_only_purges.py"


class RecordingOp:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement: object) -> None:
        self.statements.append(str(statement))

    def f(self, name: str) -> str:
        return name

    def drop_constraint(self, name: str, table: str, type_: str) -> None:
        self.statements.append(f"DROP CONSTRAINT {name} ON {table} ({type_})")

    def create_foreign_key(  # noqa: PLR0913, PLR0917
        self, name: str, source: str, referent: str, local: list[str], remote: list[str], ondelete: str
    ) -> None:
        self.statements.append(f"FOREIGN KEY {name} {source}({local[0]}) -> {referent}({remote[0]}) {ondelete}")


@pytest.fixture
def migration() -> ModuleType:
    specification = importlib.util.spec_from_file_location("migration_0016", MIGRATION)
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def run(migration: ModuleType, monkeypatch: pytest.MonkeyPatch, step: str) -> list[str]:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)
    getattr(migration, step)()
    return recorder.statements


def test_the_revision_follows_phase_eighteen(migration: ModuleType) -> None:
    assert migration.revision == "0016"
    assert migration.down_revision == "0015"


def test_the_purge_windows_match_the_retention_rules(migration: ModuleType) -> None:
    job_events = migration.PURGE_JOB_EVENTS
    moderation = migration.PURGE_MODERATION_EVENTS
    consents = migration.PURGE_USER_CONSENTS

    assert f"now()) - interval '{JOB_EVENT_RETENTION.days} days'" in job_events
    assert f"cutoff - interval '{ALLOWED_EVENT_RETENTION.days} days')" in moderation
    assert f"cutoff - interval '{FLAGGED_EVENT_RETENTION.days} days')" in moderation
    assert f"cutoff - interval '{RESOLVED_REVIEW_RETENTION.days} days'" in moderation
    assert f"deleted_at <= now() - interval '{PURGE_RETENTION.days} days'" in consents
    assert f"created_at <= now() - interval '{UNVERIFIED_RETENTION.days} days'" in consents
    for sql in (job_events, moderation):
        assert f"LIMIT least(greatest(batch, 0), {BATCH_SIZE})" in sql


def test_every_purge_runs_as_the_owner_with_a_pinned_search_path_and_no_public_execute(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    statements = run(migration, monkeypatch, "upgrade")
    functions = [statement for statement in statements if "CREATE FUNCTION motionile_purge_" in statement]

    assert len(functions) == len(migration.PURGE_SIGNATURES) == 3
    for function in functions:
        assert "SECURITY DEFINER" in function
        assert "SET search_path = pg_catalog, pg_temp" in function
        assert "set_config('motionile.allow_purge', 'on', true)" in function
        assert "set_config('motionile.allow_purge', 'off', true)" in function
    for signature in migration.PURGE_SIGNATURES:
        assert f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC" in statements


def test_a_caller_cannot_move_the_cutoff_into_the_future(migration: ModuleType) -> None:
    assert "least(as_of, now())" in migration.PURGE_JOB_EVENTS
    assert "least(as_of, now())" in migration.PURGE_MODERATION_EVENTS
    assert "as_of" not in migration.PURGE_USER_CONSENTS
    assert "least(greatest(batch, 0), 5000)" in migration.PURGE_JOB_EVENTS


def test_consents_are_purged_only_for_users_past_their_purge_window(migration: ModuleType) -> None:
    sql = migration.PURGE_USER_CONSENTS

    assert "purged.status = 'deleted' AND purged.deleted_at <= now() - interval '30 days'" in sql
    assert "purged.status = 'pending_verification'" in sql
    assert "purged.created_at <= now() - interval '7 days'" in sql


def test_moderation_events_keep_open_recent_and_held_reviews(migration: ModuleType) -> None:
    sql = migration.PURGE_MODERATION_EVENTS

    assert "review.status = 'open'" in sql
    assert "review.resolved_at >= cutoff - interval '400 days'" in sql
    assert "review.legal_hold_until > cutoff" in sql
    assert "event.decision IN ('review', 'block')" in sql
    assert "event.decision = 'allow'" in sql


def test_the_guard_lets_only_the_table_owner_use_the_purge_flag(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    (guard, *_) = run(migration, monkeypatch, "upgrade")

    assert "CREATE OR REPLACE FUNCTION forbid_append_only_mutation()" in guard
    assert "pg_catalog.pg_has_role(" in guard
    assert "SELECT relowner FROM pg_catalog.pg_class WHERE oid = TG_RELID" in guard


def test_the_downgrade_drops_the_purges_and_restores_the_flag_only_guard(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    statements = run(migration, monkeypatch, "downgrade")

    assert statements[:4] == [
        "DROP TRIGGER IF EXISTS trg_safety_reviews_keep_legal_hold ON safety_reviews",
        "DROP FUNCTION IF EXISTS motionile_keep_legal_hold()",
        "DROP CONSTRAINT fk_safety_reviews_user_id_users ON safety_reviews (foreignkey)",
        "FOREIGN KEY fk_safety_reviews_user_id_users safety_reviews(user_id) -> users(id) CASCADE",
    ]
    assert statements[4:7] == [
        f"DROP FUNCTION IF EXISTS {signature}" for signature in reversed(migration.PURGE_SIGNATURES)
    ]
    assert "pg_has_role" not in statements[-1]
    assert "current_setting('motionile.allow_purge', true) = 'on'" in statements[-1]


def test_the_application_calls_exactly_the_functions_the_migration_creates(migration: ModuleType) -> None:
    created = {signature.split("(")[0] for signature in migration.PURGE_SIGNATURES}
    called = {
        str(rule.statement).split("(")[0].removeprefix("SELECT ")
        for rule in DELETE_RULES
        if isinstance(rule, OwnerPurgeRule)
    }
    called.add(str(PURGE_CONSENTS).split("(")[0].removeprefix("SELECT "))

    assert called == created


def test_a_user_with_a_safety_review_is_never_removed_by_a_cascade(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    statements = run(migration, monkeypatch, "upgrade")

    assert "FOREIGN KEY fk_safety_reviews_user_id_users safety_reviews(user_id) -> users(id) RESTRICT" in statements
    assert statements.index("DROP CONSTRAINT fk_safety_reviews_user_id_users ON safety_reviews (foreignkey)") < (
        statements.index("FOREIGN KEY fk_safety_reviews_user_id_users safety_reviews(user_id) -> users(id) RESTRICT")
    )


def test_a_review_under_legal_hold_can_be_neither_deleted_nor_shortened_except_by_an_owner_purge(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    statements = run(migration, monkeypatch, "upgrade")
    function = migration.KEEP_LEGAL_HOLD

    assert statements[-2:] == [function, migration.KEEP_LEGAL_HOLD_TRIGGER]
    assert "OLD.legal_hold_until IS NULL OR OLD.legal_hold_until <= now()" in function
    assert "NEW.legal_hold_until >= OLD.legal_hold_until" in function
    assert "pg_catalog.pg_has_role(" in function
    assert "BEFORE UPDATE OR DELETE ON safety_reviews" in migration.KEEP_LEGAL_HOLD_TRIGGER
