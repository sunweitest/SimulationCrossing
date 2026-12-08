"""game_sessions campaign fields

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa

revision = "e7f8a9b0c1d2"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("game_sessions", sa.Column("campaign_id", sa.String(), nullable=True))
    op.add_column("game_sessions", sa.Column("campaign_version", sa.Integer(), nullable=True))
    op.add_column("game_sessions", sa.Column("campaign_state", sa.JSON(), nullable=True))
    op.create_index("ix_game_sessions_campaign_id", "game_sessions", ["campaign_id"])


def downgrade() -> None:
    op.drop_index("ix_game_sessions_campaign_id", table_name="game_sessions")
    op.drop_column("game_sessions", "campaign_state")
    op.drop_column("game_sessions", "campaign_version")
    op.drop_column("game_sessions", "campaign_id")
