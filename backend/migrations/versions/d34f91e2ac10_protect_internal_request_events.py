"""Protect internal request event notes.

Revision ID: d34f91e2ac10
Revises: 25c0b6287dba
"""

import sqlalchemy as sa
from alembic import op

revision = "d34f91e2ac10"
down_revision = "25c0b6287dba"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "request_events",
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.alter_column("request_events", "is_public", server_default=None)


def downgrade() -> None:
    op.drop_column("request_events", "is_public")
