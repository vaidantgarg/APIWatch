"""Encrypted profiles. Deliberately leave all legacy bindings unapproved."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_profiles",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("url", sa.String(2048), nullable=False),
        sa.Column("methods", sa.JSON(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary()),
        sa.Column("key_version", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "id", name="uq_profile_owner"),
        sa.UniqueConstraint("user_id", "name", name="uq_profile_name"),
    )
    op.create_index("ix_auth_profiles_user_id", "auth_profiles", ["user_id"])
    with op.batch_alter_table("monitors") as monitors:
        monitors.add_column(sa.Column("auth_profile_id", sa.String(64)))
        monitors.create_foreign_key(
            "fk_monitor_owned_profile", "auth_profiles", ["user_id", "auth_profile_id"], ["user_id", "id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("monitors") as monitors:
        monitors.drop_constraint("fk_monitor_owned_profile", type_="foreignkey")
        monitors.drop_column("auth_profile_id")
    op.drop_table("auth_profiles")
