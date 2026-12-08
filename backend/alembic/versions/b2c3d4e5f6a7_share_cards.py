"""share_cards

Revision ID: b2c3d4e5f6a7
Revises: e1f2a3b4c5d6
Create Date: 2026-12-08

公开分享战报：一张存档最多一条 active 记录，token 只存 SHA-256。
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "b2c3d4e5f6a7"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "share_cards",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "game_session_id",
            sa.Integer(),
            sa.ForeignKey("game_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "owner_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("public_token_hash", sa.String(length=64), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("challenge_config", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_share_cards_game_session_id", "share_cards", ["game_session_id"])
    op.create_index("ix_share_cards_owner_user_id", "share_cards", ["owner_user_id"])
    op.create_index("ux_share_cards_token", "share_cards", ["public_token_hash"], unique=True)
    op.create_index(
        "ux_share_cards_active",
        "share_cards",
        ["game_session_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )


def downgrade() -> None:
    op.drop_index("ux_share_cards_active", table_name="share_cards")
    op.drop_index("ux_share_cards_token", table_name="share_cards")
    op.drop_index("ix_share_cards_owner_user_id", table_name="share_cards")
    op.drop_index("ix_share_cards_game_session_id", table_name="share_cards")
    op.drop_table("share_cards")
