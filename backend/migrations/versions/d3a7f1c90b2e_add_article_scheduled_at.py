"""add scheduled_at to articles

Revision ID: d3a7f1c90b2e
Revises: c9e2f6a718b4
Create Date: 2026-10-17 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d3a7f1c90b2e"
down_revision: Union[str, Sequence[str], None] = "c9e2f6a718b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add the nullable scheduled publish time and index it for the poller."""
    op.add_column(
        "articles",
        sa.Column("scheduled_at", sa.DateTime(), nullable=True),
    )
    op.create_index(
        op.f("ix_articles_scheduled_at"),
        "articles",
        ["scheduled_at"],
        unique=False,
    )


def downgrade() -> None:
    """Remove the scheduled publish time."""
    op.drop_index(op.f("ix_articles_scheduled_at"), table_name="articles")
    op.drop_column("articles", "scheduled_at")
