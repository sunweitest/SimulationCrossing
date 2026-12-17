"""世界分享（custom_worlds.is_shared/play_count）+ 世界短评评分（world_reviews）

Revision ID: d1e2f3a4b5c6
Revises: c9d0e1f2a3b4
Create Date: 2026-12-17
"""
from alembic import op
import sqlalchemy as sa

revision = "d1e2f3a4b5c6"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("custom_worlds", sa.Column("is_shared", sa.Boolean(), nullable=False, server_default="false"))
    op.add_column("custom_worlds", sa.Column("shared_at", sa.DateTime(), nullable=True))
    op.add_column("custom_worlds", sa.Column("play_count", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix_custom_worlds_is_shared", "custom_worlds", ["is_shared"])

    op.create_table(
        "world_reviews",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("world_type", sa.String(16), nullable=False),
        sa.Column("world_ref", sa.String(64), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("world_type", "world_ref", "user_id", name="uq_world_review_per_user"),
    )
    op.create_index("ix_world_reviews_id", "world_reviews", ["id"])
    op.create_index("ix_world_reviews_user_id", "world_reviews", ["user_id"])
    op.create_index("ix_world_reviews_world", "world_reviews", ["world_type", "world_ref"])


def downgrade() -> None:
    op.drop_index("ix_world_reviews_world", table_name="world_reviews")
    op.drop_index("ix_world_reviews_user_id", table_name="world_reviews")
    op.drop_index("ix_world_reviews_id", table_name="world_reviews")
    op.drop_table("world_reviews")
    op.drop_index("ix_custom_worlds_is_shared", table_name="custom_worlds")
    op.drop_column("custom_worlds", "play_count")
    op.drop_column("custom_worlds", "shared_at")
    op.drop_column("custom_worlds", "is_shared")
