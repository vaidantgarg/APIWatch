"""Require explicit proof of inbox control for protected checks."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as users:
        users.add_column(sa.Column("email_verified_at", sa.DateTime(timezone=True)))
        users.add_column(sa.Column("verification_digest", sa.String(64)))
        users.add_column(sa.Column("verification_expires_at", sa.DateTime(timezone=True)))
        users.create_unique_constraint("uq_users_verification_digest", ["verification_digest"])


def downgrade() -> None:
    with op.batch_alter_table("users") as users:
        users.drop_constraint("uq_users_verification_digest", type_="unique")
        users.drop_column("verification_expires_at")
        users.drop_column("verification_digest")
        users.drop_column("email_verified_at")
