"""Store observed TLS expiry and deduplicate certificate warnings."""

import sqlalchemy as sa
from alembic import op

revision = "0003_tls"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("monitors", sa.Column("tls_expires_at", sa.DateTime(timezone=True)))
    op.add_column("monitors", sa.Column("tls_checked_at", sa.DateTime(timezone=True)))
    op.add_column("incidents", sa.Column("tls_hostname", sa.String(253)))
    op.add_column("incidents", sa.Column("tls_expires_at", sa.DateTime(timezone=True)))
    op.create_index("uq_incidents_tls_certificate", "incidents", ["monitor_id", "tls_hostname", "tls_expires_at"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_incidents_tls_certificate", table_name="incidents")
    op.drop_column("incidents", "tls_expires_at")
    op.drop_column("incidents", "tls_hostname")
    op.drop_column("monitors", "tls_checked_at")
    op.drop_column("monitors", "tls_expires_at")
