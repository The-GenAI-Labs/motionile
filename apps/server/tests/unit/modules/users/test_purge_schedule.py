import importlib
from datetime import UTC, datetime

from sqlalchemy.dialects import postgresql

from motionile.core.tasks.registry import TASK_MODULES
from motionile.modules.users import purge_registry
from motionile.modules.users.tasks import purge_candidates, purge_deleted_users

NOW = datetime(2026, 11, 4, 3, 20, tzinfo=UTC)


def sql() -> str:
    statement = purge_candidates(NOW)
    return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def test_deleted_accounts_are_purged_thirty_days_after_deletion_until_anonymized() -> None:
    text = sql()

    assert "users.status = 'deleted'" in text
    assert "users.deleted_at <= '2026-10-05 03:20:00+00:00'" in text
    assert "users.name IS NOT NULL" in text
    assert "users.avatar_storage_key IS NOT NULL" in text
    assert "EXISTS (SELECT" in text
    assert "FOR UPDATE SKIP LOCKED" in text


def test_never_verified_accounts_are_purged_after_seven_days() -> None:
    text = sql()

    assert "users.status = 'pending_verification'" in text
    assert "users.created_at <= '2026-10-28 03:20:00+00:00'" in text


def test_the_purge_runs_daily_and_knows_the_trust_hooks() -> None:
    importlib.import_module("motionile.modules.moderation")
    importlib.import_module("motionile.modules.support")

    assert purge_deleted_users.name.removeprefix("motionile:") == "users.purge"
    assert "motionile.modules.users.tasks" in TASK_MODULES
    assert {"auth", "moderation", "support"} <= set(purge_registry.names())
