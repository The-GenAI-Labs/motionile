from typing import Final

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

OWNER_ONLY_GUARD: Final = """
CREATE OR REPLACE FUNCTION forbid_append_only_mutation() RETURNS trigger
LANGUAGE plpgsql AS $guard$
BEGIN
    IF pg_trigger_depth() > 1 THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    IF TG_OP = 'DELETE'
        AND current_setting('motionile.allow_purge', true) = 'on'
        AND pg_catalog.pg_has_role(
            current_user,
            (SELECT relowner FROM pg_catalog.pg_class WHERE oid = TG_RELID),
            'MEMBER'
        ) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$guard$
"""

GUC_GUARD: Final = """
CREATE OR REPLACE FUNCTION forbid_append_only_mutation() RETURNS trigger
LANGUAGE plpgsql AS $guard$
BEGIN
    IF pg_trigger_depth() > 1 THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    IF TG_OP = 'DELETE' AND current_setting('motionile.allow_purge', true) = 'on' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END
$guard$
"""

PURGE_JOB_EVENTS: Final = """
CREATE FUNCTION motionile_purge_job_events(as_of timestamptz, batch integer) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $purge$
DECLARE
    removed integer;
BEGIN
    PERFORM set_config('motionile.allow_purge', 'on', true);
    DELETE FROM public.job_events
    WHERE id IN (
        SELECT id FROM public.job_events
        WHERE created_at < least(as_of, now()) - interval '90 days'
        LIMIT least(greatest(batch, 0), 5000)
    );
    GET DIAGNOSTICS removed = ROW_COUNT;
    PERFORM set_config('motionile.allow_purge', 'off', true);
    RETURN removed;
END
$purge$
"""

PURGE_MODERATION_EVENTS: Final = """
CREATE FUNCTION motionile_purge_moderation_events(flagged boolean, as_of timestamptz, batch integer)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $purge$
DECLARE
    cutoff timestamptz := least(as_of, now());
    removed integer;
BEGIN
    PERFORM set_config('motionile.allow_purge', 'on', true);
    DELETE FROM public.moderation_events
    WHERE id IN (
        SELECT event.id FROM public.moderation_events AS event
        WHERE (
            (flagged AND event.decision IN ('review', 'block')
                AND event.created_at < cutoff - interval '400 days')
            OR (NOT flagged AND event.decision = 'allow'
                AND event.created_at < cutoff - interval '90 days')
        )
        AND NOT EXISTS (
            SELECT 1 FROM public.safety_reviews AS review
            WHERE review.event_id = event.id
              AND (
                review.status = 'open'
                OR review.resolved_at >= cutoff - interval '400 days'
                OR review.legal_hold_until > cutoff
              )
        )
        LIMIT least(greatest(batch, 0), 5000)
    );
    GET DIAGNOSTICS removed = ROW_COUNT;
    PERFORM set_config('motionile.allow_purge', 'off', true);
    RETURN removed;
END
$purge$
"""

PURGE_USER_CONSENTS: Final = """
CREATE FUNCTION motionile_purge_user_consents(purged_user_id uuid) RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $purge$
DECLARE
    removed integer;
BEGIN
    PERFORM set_config('motionile.allow_purge', 'on', true);
    DELETE FROM public.user_consents
    WHERE user_id = purged_user_id
      AND EXISTS (
        SELECT 1 FROM public.users AS purged
        WHERE purged.id = purged_user_id
          AND (
            (purged.status = 'deleted' AND purged.deleted_at <= now() - interval '30 days')
            OR (purged.status = 'pending_verification'
                AND purged.created_at <= now() - interval '7 days')
          )
      );
    GET DIAGNOSTICS removed = ROW_COUNT;
    PERFORM set_config('motionile.allow_purge', 'off', true);
    RETURN removed;
END
$purge$
"""

KEEP_LEGAL_HOLD: Final = """
CREATE FUNCTION motionile_keep_legal_hold() RETURNS trigger
LANGUAGE plpgsql AS $hold$
BEGIN
    IF OLD.legal_hold_until IS NULL OR OLD.legal_hold_until <= now() THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.legal_hold_until IS NOT NULL AND NEW.legal_hold_until >= OLD.legal_hold_until THEN
        RETURN NEW;
    END IF;
    IF current_setting('motionile.allow_purge', true) = 'on'
        AND pg_catalog.pg_has_role(
            current_user,
            (SELECT relowner FROM pg_catalog.pg_class WHERE oid = TG_RELID),
            'MEMBER'
        ) THEN
        RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
    END IF;
    RAISE EXCEPTION 'safety review % is under legal hold until %', OLD.id, OLD.legal_hold_until
        USING ERRCODE = 'insufficient_privilege';
END
$hold$
"""
KEEP_LEGAL_HOLD_TRIGGER: Final = """
CREATE TRIGGER trg_safety_reviews_keep_legal_hold
BEFORE UPDATE OR DELETE ON safety_reviews
FOR EACH ROW EXECUTE FUNCTION motionile_keep_legal_hold()
"""
REVIEW_USER_FOREIGN_KEY: Final = "fk_safety_reviews_user_id_users"

PURGE_SIGNATURES: Final = (
    "motionile_purge_job_events(timestamptz, integer)",
    "motionile_purge_moderation_events(boolean, timestamptz, integer)",
    "motionile_purge_user_consents(uuid)",
)


def upgrade() -> None:
    op.execute(OWNER_ONLY_GUARD)
    for statement in (PURGE_JOB_EVENTS, PURGE_MODERATION_EVENTS, PURGE_USER_CONSENTS):
        op.execute(statement)
    for signature in PURGE_SIGNATURES:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    op.drop_constraint(op.f(REVIEW_USER_FOREIGN_KEY), "safety_reviews", type_="foreignkey")
    op.create_foreign_key(
        op.f(REVIEW_USER_FOREIGN_KEY), "safety_reviews", "users", ["user_id"], ["id"], ondelete="RESTRICT"
    )
    op.execute(KEEP_LEGAL_HOLD)
    op.execute(KEEP_LEGAL_HOLD_TRIGGER)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_safety_reviews_keep_legal_hold ON safety_reviews")
    op.execute("DROP FUNCTION IF EXISTS motionile_keep_legal_hold()")
    op.drop_constraint(op.f(REVIEW_USER_FOREIGN_KEY), "safety_reviews", type_="foreignkey")
    op.create_foreign_key(
        op.f(REVIEW_USER_FOREIGN_KEY), "safety_reviews", "users", ["user_id"], ["id"], ondelete="CASCADE"
    )
    for signature in reversed(PURGE_SIGNATURES):
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    op.execute(GUC_GUARD)
