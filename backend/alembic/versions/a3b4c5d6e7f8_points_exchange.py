"""game_sessions.bonus_actions + action_exchanges：积分兑换本局行动次数

Revision ID: a3b4c5d6e7f8
Revises: f9e8d7c6b5a4
Create Date: 2027-01-02
"""
from alembic import op
import sqlalchemy as sa


revision = "a3b4c5d6e7f8"
down_revision = "f9e8d7c6b5a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "game_sessions",
        sa.Column("bonus_actions", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.create_table(
        "action_exchanges",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("game_session_id", sa.Integer(), nullable=True),
        sa.Column("points_spent", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["game_session_id"], ["game_sessions.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_action_exchanges_id", "action_exchanges", ["id"])
    op.create_index("ix_action_exchanges_user_id", "action_exchanges", ["user_id"])
    op.create_index("ix_action_exchanges_game_session_id", "action_exchanges", ["game_session_id"])
    op.create_index("ix_action_exchanges_user_created", "action_exchanges", ["user_id", "created_at"])


def downgrade() -> None:
    op.drop_table("action_exchanges")
    op.drop_column("game_sessions", "bonus_actions")
