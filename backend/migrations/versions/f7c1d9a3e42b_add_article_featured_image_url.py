"""add featured_image_url to articles

Revision ID: f7c1d9a3e42b
Revises: e5b2a6d14c7f
Create Date: 2026-10-19 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f7c1d9a3e42b"
down_revision: Union[str, Sequence[str], None] = "e5b2a6d14c7f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "articles",
        sa.Column("featured_image_url", sa.String(length=1024), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("articles", "featured_image_url")
