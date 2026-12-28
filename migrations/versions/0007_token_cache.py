"""Renewal leases and encrypted, version-bound access tokens."""
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("auth_profiles", sa.Column("cached_token", sa.LargeBinary()))
    op.add_column("auth_profiles", sa.Column("refresh_at", sa.DateTime(timezone=True)))
    op.add_column("auth_profiles", sa.Column("lease_id", sa.String(32)))
    op.add_column("auth_profiles", sa.Column("lease_until", sa.DateTime(timezone=True)))


def downgrade() -> None:
    for name in ("lease_until", "lease_id", "refresh_at", "cached_token"):
        op.drop_column("auth_profiles", name)
