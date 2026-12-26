"""custom_timelines：玩家自建时间节点（仅本人可见）+ game_sessions.custom_timeline_id

Revision ID: f3a4b5c6d7e8
Revises: e2f3a4b5c6d7
Create Date: 2026-12-24
"""
from alembic import op
import sqlalchemy as sa

revision = "f3a4b5c6d7e8"
down_revision = "e2f3a4b5c6d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "custom_timelines",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("novel", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("setting", sa.Text(), nullable=False),
        sa.Column("opening", sa.Text(), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default="pending_review"),
        sa.Column("review_category", sa.String(), nullable=True),
        sa.Column("review_reason", sa.String(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("user_id", "novel", "name", name="uq_custom_timeline_user_novel_name"),
    )
    op.create_index("ix_custom_timelines_id", "custom_timelines", ["id"])
    op.create_index("ix_custom_timelines_user_id", "custom_timelines", ["user_id"])
    op.create_index("ix_custom_timelines_novel", "custom_timelines", ["novel"])
    op.add_column(
        "game_sessions",
        sa.Column(
            "custom_timeline_id",
            sa.Integer(),
            sa.ForeignKey("custom_timelines.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index("ix_game_sessions_custom_timeline_id", "game_sessions", ["custom_timeline_id"])


def downgrade() -> None:
    op.drop_index("ix_game_sessions_custom_timeline_id", table_name="game_sessions")
    op.drop_column("game_sessions", "custom_timeline_id")
    op.drop_table("custom_timelines")
