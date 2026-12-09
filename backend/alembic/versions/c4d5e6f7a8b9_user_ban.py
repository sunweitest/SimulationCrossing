"""user ban fields

Revision ID: c4d5e6f7a8b9
Revises: e9f0a1b2c3d4
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

revision = "c4d5e6f7a8b9"
down_revision = "e9f0a1b2c3d4"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("banned_at", sa.DateTime(), nullable=True))
    op.add_column("users", sa.Column("ban_reason", sa.String(length=200), nullable=True))


def downgrade():
    op.drop_column("users", "ban_reason")
    op.drop_column("users", "banned_at")
