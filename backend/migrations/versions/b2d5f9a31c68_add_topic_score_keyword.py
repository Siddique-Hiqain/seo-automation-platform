"""add score_keyword to topics

Revision ID: b2d5f9a31c68
Revises: a1c4e8f27d90
Create Date: 2026-11-14 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b2d5f9a31c68"
down_revision: Union[str, Sequence[str], None] = "a1c4e8f27d90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Remember which primary keyword a topic's priority score was based on."""
    op.add_column(
        "topics",
        sa.Column("score_keyword", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("topics", "score_keyword")
