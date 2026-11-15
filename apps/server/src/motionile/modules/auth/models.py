from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, Integer, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import CITEXT, INET
from sqlalchemy.orm import Mapped, mapped_column

from motionile.core.db import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Credential(TimestampMixin, Base):
    __tablename__ = "credentials"
    __table_args__ = (CheckConstraint("password_hash LIKE '$argon2id$%'", name="password_hash_argon2id"),)

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    password_hash: Mapped[str]
    password_updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class OAuthIdentity(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "oauth_identities"
    __table_args__ = (
        UniqueConstraint("provider", "subject"),
        CheckConstraint("provider IN ('google', 'github', 'microsoft')", name="provider"),
        CheckConstraint("char_length(subject) BETWEEN 1 AND 255", name="subject_length"),
        Index("ix_oauth_identities_user_id", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str]
    subject: Mapped[str]
    email: Mapped[str | None] = mapped_column(CITEXT())
    email_verified: Mapped[bool] = mapped_column(server_default=text("false"))
    last_login_at: Mapped[datetime | None]


class Session(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_length"),
        CheckConstraint("idle_expires_at <= absolute_expires_at", name="expiry_order"),
        CheckConstraint(
            "revoke_reason IS NULL OR revoke_reason IN "
            "('logout', 'logout_all', 'reuse_detected', 'password_changed', 'admin', 'user_suspended')",
            name="revoke_reason",
        ),
        CheckConstraint("(revoked_at IS NULL) = (revoke_reason IS NULL)", name="revocation_consistent"),
        CheckConstraint("user_agent IS NULL OR char_length(user_agent) <= 512", name="user_agent_length"),
        Index(
            "ix_sessions_user_id_created_at",
            "user_id",
            "created_at",
            postgresql_where=text("revoked_at IS NULL AND rotated_at IS NULL"),
        ),
        Index("ix_sessions_user_id", "user_id"),
        Index("ix_sessions_family_id", "family_id"),
        Index("ix_sessions_parent_id", "parent_id"),
        Index("ix_sessions_absolute_expires_at", "absolute_expires_at"),
    )

    family_id: Mapped[UUID]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[bytes] = mapped_column(unique=True)
    parent_id: Mapped[UUID | None] = mapped_column(ForeignKey("sessions.id", ondelete="SET NULL"))
    rotated_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    revoke_reason: Mapped[str | None]
    idle_expires_at: Mapped[datetime]
    absolute_expires_at: Mapped[datetime]
    ip: Mapped[str | None] = mapped_column(INET())
    user_agent: Mapped[str | None]
    device_label: Mapped[str | None]
    last_used_at: Mapped[datetime] = mapped_column(server_default=func.now())
    mfa_verified_at: Mapped[datetime | None]


MFA_FACTOR_KINDS = ("totp",)


class MfaFactor(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "mfa_factors"
    __table_args__ = (
        UniqueConstraint("user_id", "kind"),
        CheckConstraint("kind IN ('totp')", name="kind"),
        CheckConstraint("octet_length(secret_nonce) = 12", name="secret_nonce_length"),
        CheckConstraint("octet_length(secret_ciphertext) > 16", name="secret_ciphertext_length"),
        CheckConstraint("key_version >= 1", name="key_version_positive"),
        CheckConstraint("last_used_step IS NULL OR last_used_step >= 0", name="last_used_step_positive"),
        CheckConstraint("last_used_step IS NULL OR confirmed_at IS NOT NULL", name="used_after_confirmation"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str]
    secret_ciphertext: Mapped[bytes]
    secret_nonce: Mapped[bytes]
    key_version: Mapped[int] = mapped_column(Integer)
    confirmed_at: Mapped[datetime | None]
    last_used_step: Mapped[int | None] = mapped_column(BigInteger)


class MfaRecoveryCode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "mfa_recovery_codes"
    __table_args__ = (
        CheckConstraint("code_hash LIKE '$argon2id$%'", name="code_hash_argon2id"),
        Index("ix_mfa_recovery_codes_user_id", "user_id"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    code_hash: Mapped[str]
    used_at: Mapped[datetime | None]
