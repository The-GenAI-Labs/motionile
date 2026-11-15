from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def timestamps() -> list[sa.Column[datetime]]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def create_mfa_factors() -> None:
    op.create_table(
        "mfa_factors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("secret_ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("secret_nonce", sa.LargeBinary(), nullable=False),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_step", sa.BigInteger(), nullable=True),
        *timestamps(),
        sa.CheckConstraint("kind IN ('totp')", name=op.f("ck_mfa_factors_kind")),
        sa.CheckConstraint("octet_length(secret_nonce) = 12", name=op.f("ck_mfa_factors_secret_nonce_length")),
        sa.CheckConstraint(
            "octet_length(secret_ciphertext) > 16", name=op.f("ck_mfa_factors_secret_ciphertext_length")
        ),
        sa.CheckConstraint("key_version >= 1", name=op.f("ck_mfa_factors_key_version_positive")),
        sa.CheckConstraint(
            "last_used_step IS NULL OR last_used_step >= 0", name=op.f("ck_mfa_factors_last_used_step_positive")
        ),
        sa.CheckConstraint(
            "last_used_step IS NULL OR confirmed_at IS NOT NULL",
            name=op.f("ck_mfa_factors_used_after_confirmation"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_mfa_factors_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mfa_factors")),
        sa.UniqueConstraint("user_id", "kind", name=op.f("uq_mfa_factors_user_id_kind")),
    )


def create_mfa_recovery_codes() -> None:
    op.create_table(
        "mfa_recovery_codes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", sa.Text(), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        *timestamps(),
        sa.CheckConstraint("code_hash LIKE '$argon2id$%'", name=op.f("ck_mfa_recovery_codes_code_hash_argon2id")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_mfa_recovery_codes_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mfa_recovery_codes")),
    )
    op.create_index(op.f("ix_mfa_recovery_codes_user_id"), "mfa_recovery_codes", ["user_id"])


def upgrade() -> None:
    op.add_column("sessions", sa.Column("mfa_verified_at", sa.DateTime(timezone=True), nullable=True))
    create_mfa_factors()
    create_mfa_recovery_codes()


def downgrade() -> None:
    op.drop_table("mfa_recovery_codes")
    op.drop_table("mfa_factors")
    op.drop_column("sessions", "mfa_verified_at")
