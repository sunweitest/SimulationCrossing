"""扫码付款订单（人审开通）

Revision ID: b7c8d9e0f1a2
Revises: c4d5e6f7a8b9
Create Date: 2026-12-10
"""
from alembic import op
import sqlalchemy as sa

revision = "b7c8d9e0f1a2"
down_revision = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payment_orders",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("plan", sa.String(length=16), nullable=False),
        sa.Column("tier", sa.String(length=12), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(length=12), nullable=False),
        sa.Column("screenshot", sa.String(length=255), nullable=False),
        sa.Column("payer_note", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="pending"),
        sa.Column("admin_note", sa.String(length=200), nullable=True),
        sa.Column("reviewer", sa.String(length=40), nullable=True),
        sa.Column("granted_days", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("reviewed_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_payment_orders_id", "payment_orders", ["id"])
    op.create_index("ix_payment_orders_user_id", "payment_orders", ["user_id"])
    op.create_index("ix_payment_orders_status", "payment_orders", ["status"])
    op.create_index("ix_payment_orders_created_at", "payment_orders", ["created_at"])
    op.create_index(
        "ix_payment_orders_status_created", "payment_orders", ["status", "created_at"]
    )


def downgrade() -> None:
    op.drop_table("payment_orders")
