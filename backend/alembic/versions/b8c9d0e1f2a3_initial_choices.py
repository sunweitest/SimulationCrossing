"""character_timelines.initial_choices

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-12-01
"""

from alembic import op
import sqlalchemy as sa


revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "character_timelines",
        sa.Column("initial_choices", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("character_timelines", "initial_choices")
