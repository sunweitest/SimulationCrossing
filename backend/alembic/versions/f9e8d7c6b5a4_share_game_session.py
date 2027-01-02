"""game_sessions.is_shared / shared_at：存档可主动分享到天梯

Revision ID: f9e8d7c6b5a4
Revises: f3a4b5c6d7e8
Create Date: 2027-01-02
"""
from alembic import op
import sqlalchemy as sa


revision = "f9e8d7c6b5a4"
down_revision = "f3a4b5c6d7e8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "game_sessions",
        sa.Column("is_shared", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column("game_sessions", sa.Column("shared_at", sa.DateTime(), nullable=True))
    op.create_index("ix_game_sessions_is_shared", "game_sessions", ["is_shared"])


def downgrade() -> None:
    op.drop_index("ix_game_sessions_is_shared", table_name="game_sessions")
    op.drop_column("game_sessions", "shared_at")
    op.drop_column("game_sessions", "is_shared")
