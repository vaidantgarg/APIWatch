"""Add password recovery and session revocation to accounts."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as users:
        users.add_column(sa.Column("session_version", sa.Integer(), nullable=False, server_default="0"))
        users.add_column(sa.Column("reset_token_digest", sa.String(64)))
        users.add_column(sa.Column("reset_expires_at", sa.DateTime(timezone=True)))
        users.create_unique_constraint("uq_users_reset_token_digest", ["reset_token_digest"])


def downgrade() -> None:
    with op.batch_alter_table("users") as users:
        users.drop_constraint("uq_users_reset_token_digest", type_="unique")
        users.drop_column("reset_expires_at")
        users.drop_column("reset_token_digest")
        users.drop_column("session_version")
