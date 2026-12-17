"""玩家自建世界（custom_worlds）+ 会话绑定 custom_world_id

Revision ID: c9d0e1f2a3b4
Revises: b7c8d9e0f1a2
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa

revision = "c9d0e1f2a3b4"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "custom_worlds",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("tagline", sa.String(length=60), nullable=True),
        sa.Column("worldview", sa.Text(), nullable=False),
        sa.Column("timelines", sa.JSON(), nullable=False),
        sa.Column("characters", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending_review", nullable=False),
        sa.Column("review_category", sa.String(length=40), nullable=True),
        sa.Column("review_reason", sa.String(length=200), nullable=True),
        sa.Column("reviewed_by", sa.String(length=40), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "name", name="uq_custom_worlds_user_name"),
    )
    op.create_index("ix_custom_worlds_id", "custom_worlds", ["id"])
    op.create_index("ix_custom_worlds_user_id", "custom_worlds", ["user_id"])
    op.create_index("ix_custom_worlds_status", "custom_worlds", ["status"])

    op.add_column("game_sessions", sa.Column("custom_world_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "game_sessions_custom_world_id_fkey",
        "game_sessions",
        "custom_worlds",
        ["custom_world_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_game_sessions_custom_world_id", "game_sessions", ["custom_world_id"])


def downgrade():
    op.drop_index("ix_game_sessions_custom_world_id", table_name="game_sessions")
    op.drop_constraint("game_sessions_custom_world_id_fkey", "game_sessions", type_="foreignkey")
    op.drop_column("game_sessions", "custom_world_id")
    op.drop_index("ix_custom_worlds_status", table_name="custom_worlds")
    op.drop_index("ix_custom_worlds_user_id", table_name="custom_worlds")
    op.drop_index("ix_custom_worlds_id", table_name="custom_worlds")
    op.drop_table("custom_worlds")
