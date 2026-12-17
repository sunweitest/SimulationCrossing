"""novel_configs.intro：世界简介（界面展示 + prompt 背景）

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-12-17
"""
from alembic import op
import sqlalchemy as sa

revision = "e2f3a4b5c6d7"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("novel_configs", sa.Column("intro", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("novel_configs", "intro")
