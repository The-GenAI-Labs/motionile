import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
import sqlalchemy as sa

from motionile.modules.integrations import IntegrationUsage, McpClient, McpGrant

VERSIONS = Path(__file__).resolve().parents[3] / "migrations" / "versions"
MIGRATION = VERSIONS / "20261116_0015_mcp_hardening.py"
MODELS: dict[str, Any] = {"mcp_clients": McpClient, "mcp_grants": McpGrant, "integration_usage": IntegrationUsage}
SUPERSEDED_BY_STUDIO = frozenset({"ck_mcp_clients_allowed_scopes_valid", "ck_integration_usage_reference_type"})


def load(path: Path, name: str) -> ModuleType:
    specification = importlib.util.spec_from_file_location(name, path)
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


class RecordingOp:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[object, ...]]] = []
        self.checks: dict[str, str] = {}
        self.added: dict[str, sa.Column[Any]] = {}

    @staticmethod
    def f(name: str) -> str:
        return name

    def add_column(self, table: str, column: sa.Column[Any]) -> None:
        self.added[f"{table}.{column.name}"] = column
        self.calls.append(("add_column", (table, column.name)))

    def drop_column(self, table: str, name: str) -> None:
        self.calls.append(("drop_column", (table, name)))

    def create_check_constraint(self, name: str, table: str, condition: str) -> None:
        self.checks[name] = condition
        self.calls.append(("create_check_constraint", (table, name)))

    def drop_constraint(self, name: str, table: str, *, type_: str) -> None:
        self.calls.append(("drop_constraint", (table, name, type_)))

    def execute(self, statement: str) -> None:
        self.calls.append(("execute", (statement,)))


@pytest.fixture
def migration() -> ModuleType:
    return load(MIGRATION, "migration_0015")


def run(migration: ModuleType, monkeypatch: pytest.MonkeyPatch, step: str) -> RecordingOp:
    recorder = RecordingOp()
    monkeypatch.setattr(migration, "op", recorder)
    getattr(migration, step)()
    return recorder


def model_checks() -> dict[str, str]:
    found: dict[str, str] = {}
    for model in MODELS.values():
        table = cast("sa.Table", model.__table__)
        for item in table.constraints:
            if isinstance(item, sa.CheckConstraint):
                found[str(item.name)] = str(item.sqltext)
    return found


def test_the_revision_follows_the_preferences_revision(migration: ModuleType) -> None:
    assert migration.revision == "0015"
    assert migration.down_revision == "0014"


def test_every_new_or_replaced_check_matches_the_models(migration: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    upgraded = run(migration, monkeypatch, "upgrade")
    expected = model_checks()

    assert set(upgraded.checks) == {
        "ck_mcp_clients_token_endpoint_auth_method",
        "ck_mcp_clients_secret_matches_type",
        "ck_mcp_clients_jwks_matches_type",
        "ck_mcp_clients_private_key_jwt_document_only",
        "ck_mcp_clients_jwks_uri_format",
        "ck_mcp_clients_allowed_scopes_valid",
        "ck_mcp_grants_revoke_reason",
        "ck_integration_usage_reference_type",
    }
    for name, condition in upgraded.checks.items():
        if name in SUPERSEDED_BY_STUDIO:
            continue
        assert condition == expected[name], name
    assert upgraded.checks["ck_integration_usage_reference_type"] == (
        "reference_type IN ('job', 'publication', 'publication_target')"
    )
    assert upgraded.checks["ck_mcp_clients_allowed_scopes_valid"] == migration.ALLOWED_SCOPES_RULE


def test_the_new_columns_are_nullable_expand_steps_matching_the_model(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    upgraded = run(migration, monkeypatch, "upgrade")
    table = cast("sa.Table", McpClient.__table__)

    for name in ("jwks_uri", "allowed_scopes"):
        column = upgraded.added[f"mcp_clients.{name}"]
        assert column.nullable
        assert column.server_default is None
        assert table.columns[name].nullable
    assert isinstance(upgraded.added["mcp_clients.allowed_scopes"].type, sa.ARRAY)


def test_the_downgrade_refuses_new_values_first_and_reverses_the_upgrade(
    migration: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    downgraded = run(migration, monkeypatch, "downgrade")

    assert downgraded.calls[0][0] == "execute"
    guard = str(downgraded.calls[0][1][0])
    assert "token_endpoint_auth_method = 'private_key_jwt'" in guard
    assert "allowed_scopes IS NOT NULL" in guard
    assert "revoke_reason = 'scope_ceiling'" in guard
    assert "reference_type = 'publication_target'" in guard
    assert downgraded.calls[-2:] == [
        ("drop_column", ("mcp_clients", "allowed_scopes")),
        ("drop_column", ("mcp_clients", "jwks_uri")),
    ]
    assert downgraded.checks["ck_integration_usage_reference_type"] == "reference_type IN ('job', 'publication')"
    assert "private_key_jwt" not in downgraded.checks["ck_mcp_clients_token_endpoint_auth_method"]
