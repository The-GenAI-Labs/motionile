import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

INTEGRATION_SCOPES = (
    "catalog:read",
    "skills:read",
    "videos:read",
    "videos:create",
    "videos:manage",
    "credits:read",
    "knowledge:read",
    "knowledge:write",
    "memory:read",
    "memory:write",
    "publishing:read",
    "publishing:write",
)
SCOPES_ARRAY = "ARRAY[" + ", ".join(f"'{scope}'" for scope in INTEGRATION_SCOPES) + "]::text[]"
EARLIER_AUTH_METHODS = "token_endpoint_auth_method IN ('none', 'client_secret_post', 'client_secret_basic')"
HARDENED_AUTH_METHODS = (
    "token_endpoint_auth_method IN ('none', 'client_secret_post', 'client_secret_basic', 'private_key_jwt')"
)
EARLIER_HASH_RULE = "(token_endpoint_auth_method = 'none') = (client_secret_hash IS NULL)"
HARDENED_HASH_RULE = (
    "(token_endpoint_auth_method IN ('client_secret_post', 'client_secret_basic')) = (client_secret_hash IS NOT NULL)"
)
JWKS_RULE = "(token_endpoint_auth_method = 'private_key_jwt') = (jwks_uri IS NOT NULL)"
DOCUMENT_ONLY_RULE = "token_endpoint_auth_method <> 'private_key_jwt' OR registration_type = 'metadata_document'"
JWKS_URI_RULE = r"jwks_uri IS NULL OR (char_length(jwks_uri) BETWEEN 1 AND 2048 AND jwks_uri ~ '^https://[^#\s]+$')"
ALLOWED_SCOPES_RULE = (
    f"allowed_scopes IS NULL OR (cardinality(allowed_scopes) >= 1 AND allowed_scopes <@ {SCOPES_ARRAY})"
)
EARLIER_REVOKE_REASONS = (
    "revoke_reason IS NULL OR revoke_reason IN "
    "('user', 'admin', 'client', 'reuse_detected', 'client_blocked', 'user_suspended', 'user_deleted')"
)
HARDENED_REVOKE_REASONS = (
    "revoke_reason IS NULL OR revoke_reason IN "
    "('user', 'admin', 'client', 'reuse_detected', 'client_blocked', 'user_suspended', 'user_deleted', "
    "'scope_ceiling')"
)
EARLIER_REFERENCE_TYPES = "reference_type IN ('job', 'publication')"
HARDENED_REFERENCE_TYPES = "reference_type IN ('job', 'publication', 'publication_target')"
REFUSE_DOWNGRADE_WITH_NEW_VALUES = """DO $guard$
BEGIN
    IF EXISTS (SELECT 1 FROM mcp_clients WHERE token_endpoint_auth_method = 'private_key_jwt') THEN
        RAISE EXCEPTION 'mcp_clients holds private_key_jwt clients; block or delete them before downgrading 0015'
            USING ERRCODE = 'object_in_use';
    END IF;
    IF EXISTS (SELECT 1 FROM mcp_clients WHERE allowed_scopes IS NOT NULL) THEN
        RAISE EXCEPTION 'mcp_clients holds scope ceilings; clear them before downgrading 0015'
            USING ERRCODE = 'object_in_use';
    END IF;
    IF EXISTS (SELECT 1 FROM mcp_grants WHERE revoke_reason = 'scope_ceiling') THEN
        RAISE EXCEPTION 'mcp_grants holds scope_ceiling revocations; 0015 cannot be downgraded'
            USING ERRCODE = 'object_in_use';
    END IF;
    IF EXISTS (SELECT 1 FROM integration_usage WHERE reference_type = 'publication_target') THEN
        RAISE EXCEPTION 'integration_usage holds publication_target rows; 0015 cannot be downgraded'
            USING ERRCODE = 'object_in_use';
    END IF;
END
$guard$"""


def replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(op.f(name), table, type_="check")
    op.create_check_constraint(op.f(name), table, condition)


def upgrade() -> None:
    op.add_column("mcp_clients", sa.Column("jwks_uri", sa.Text(), nullable=True))
    op.add_column("mcp_clients", sa.Column("allowed_scopes", postgresql.ARRAY(sa.Text()), nullable=True))
    replace_check("mcp_clients", "ck_mcp_clients_token_endpoint_auth_method", HARDENED_AUTH_METHODS)
    replace_check("mcp_clients", "ck_mcp_clients_secret_matches_type", HARDENED_HASH_RULE)
    op.create_check_constraint(op.f("ck_mcp_clients_jwks_matches_type"), "mcp_clients", JWKS_RULE)
    op.create_check_constraint(op.f("ck_mcp_clients_private_key_jwt_document_only"), "mcp_clients", DOCUMENT_ONLY_RULE)
    op.create_check_constraint(op.f("ck_mcp_clients_jwks_uri_format"), "mcp_clients", JWKS_URI_RULE)
    op.create_check_constraint(op.f("ck_mcp_clients_allowed_scopes_valid"), "mcp_clients", ALLOWED_SCOPES_RULE)
    replace_check("mcp_grants", "ck_mcp_grants_revoke_reason", HARDENED_REVOKE_REASONS)
    replace_check("integration_usage", "ck_integration_usage_reference_type", HARDENED_REFERENCE_TYPES)


def downgrade() -> None:
    op.execute(REFUSE_DOWNGRADE_WITH_NEW_VALUES)
    replace_check("integration_usage", "ck_integration_usage_reference_type", EARLIER_REFERENCE_TYPES)
    replace_check("mcp_grants", "ck_mcp_grants_revoke_reason", EARLIER_REVOKE_REASONS)
    op.drop_constraint(op.f("ck_mcp_clients_allowed_scopes_valid"), "mcp_clients", type_="check")
    op.drop_constraint(op.f("ck_mcp_clients_jwks_uri_format"), "mcp_clients", type_="check")
    op.drop_constraint(op.f("ck_mcp_clients_private_key_jwt_document_only"), "mcp_clients", type_="check")
    op.drop_constraint(op.f("ck_mcp_clients_jwks_matches_type"), "mcp_clients", type_="check")
    replace_check("mcp_clients", "ck_mcp_clients_secret_matches_type", EARLIER_HASH_RULE)
    replace_check("mcp_clients", "ck_mcp_clients_token_endpoint_auth_method", EARLIER_AUTH_METHODS)
    op.drop_column("mcp_clients", "allowed_scopes")
    op.drop_column("mcp_clients", "jwks_uri")
