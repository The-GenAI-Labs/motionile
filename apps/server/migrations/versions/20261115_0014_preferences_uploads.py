from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

MEDIA_USAGE_PERMISSION_ID = UUID("0199eb00-0000-7000-8000-000000000033")
MEDIA_USAGE_PERMISSION = "media.usage.read"
MEDIA_USAGE_DESCRIPTION = "Read scene media usage and its provider cost"
GRANT_TO_JOB_READERS = (
    "INSERT INTO role_permissions (role_id, permission_id) "
    "SELECT role_permissions.role_id, :permission_id FROM role_permissions "
    "JOIN permissions ON permissions.id = role_permissions.permission_id "
    "WHERE permissions.key = 'jobs.read_all' "
    "ON CONFLICT DO NOTHING"
)
DELETE_MEDIA_USAGE_PERMISSION = "DELETE FROM permissions WHERE key = 'media.usage.read'"
ONBOARDING_COLUMNS = ("tour_started_at", "tour_dismissed_at")


def add_onboarding_columns() -> None:
    for name in ONBOARDING_COLUMNS:
        op.add_column("user_preferences", sa.Column(name, sa.DateTime(timezone=True), nullable=True))
    op.add_column("user_preferences", sa.Column("welcome_dismissed_entry_id", sa.Uuid(), nullable=True))


def seed_media_usage_permission() -> None:
    permission_table = sa.table(
        "permissions",
        sa.column("id", sa.Uuid()),
        sa.column("key", sa.Text()),
        sa.column("description", sa.Text()),
    )
    op.bulk_insert(
        permission_table,
        [{"id": MEDIA_USAGE_PERMISSION_ID, "key": MEDIA_USAGE_PERMISSION, "description": MEDIA_USAGE_DESCRIPTION}],
    )
    grant = sa.text(GRANT_TO_JOB_READERS).bindparams(
        sa.bindparam("permission_id", MEDIA_USAGE_PERMISSION_ID, type_=sa.Uuid())
    )
    op.execute(grant)


def upgrade() -> None:
    add_onboarding_columns()
    seed_media_usage_permission()


def downgrade() -> None:
    op.execute(DELETE_MEDIA_USAGE_PERMISSION)
    op.drop_column("user_preferences", "welcome_dismissed_entry_id")
    for name in reversed(ONBOARDING_COLUMNS):
        op.drop_column("user_preferences", name)
