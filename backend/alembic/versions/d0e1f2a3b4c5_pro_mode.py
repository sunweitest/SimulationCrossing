"""pro mode: game_sessions.mode + pro_turn_runs + pro_facts

Revision ID: d0e1f2a3b4c5
Revises: b8c9d0e1f2a3
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa


revision = "d0e1f2a3b4c5"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "game_sessions",
        sa.Column("mode", sa.String(), nullable=False, server_default="fun"),
    )
    op.create_table(
        "pro_turn_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("game_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("turn_request_id", sa.String(), nullable=False),
        sa.Column("stage", sa.String(), server_default="director"),
        sa.Column("status", sa.String(), server_default="running"),
        sa.Column("request", sa.JSON(), nullable=True),
        sa.Column("products", sa.JSON(), nullable=True),
        sa.Column("scene", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("session_id", "turn_request_id", name="uq_pro_turn_request"),
    )
    op.create_index("ix_pro_turn_runs_session_id", "pro_turn_runs", ["session_id"])

    op.create_table(
        "pro_facts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("session_id", sa.Integer(), sa.ForeignKey("game_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("turn", sa.Integer(), server_default="0"),
        sa.Column("character_key", sa.String(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("kind", sa.String(), server_default="event"),
        sa.Column("visibility", sa.String(), server_default="private"),
        sa.Column("source_event", sa.String(), nullable=True),
        sa.Column("known_by", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_pro_facts_session_id", "pro_facts", ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_pro_facts_session_id", table_name="pro_facts")
    op.drop_table("pro_facts")
    op.drop_index("ix_pro_turn_runs_session_id", table_name="pro_turn_runs")
    op.drop_table("pro_turn_runs")
    op.drop_column("game_sessions", "mode")
