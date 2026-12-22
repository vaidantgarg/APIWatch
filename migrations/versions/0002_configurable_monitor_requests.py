"""Add configurable HTTP requests to monitors.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("monitors", sa.Column("method", sa.String(5), nullable=False, server_default="GET"))
    op.add_column(
        "monitors",
        sa.Column("request_config", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("monitors", "request_config")
    op.drop_column("monitors", "method")
