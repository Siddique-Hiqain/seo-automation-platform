"""add keyword library and topic keyword assignments

Revision ID: a1c4e8f27d90
Revises: f7c1d9a3e42b
Create Date: 2026-11-13 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a1c4e8f27d90"
down_revision: Union[str, Sequence[str], None] = "f7c1d9a3e42b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "keywords",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("website_id", sa.Integer(), nullable=False),
        sa.Column("keyword", sa.String(length=255), nullable=False),
        sa.Column("normalized", sa.String(length=255), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("search_volume", sa.Integer(), nullable=True),
        sa.Column("cpc", sa.Float(), nullable=True),
        sa.Column("competition", sa.String(length=100), nullable=True),
        sa.Column("metrics_fetched_at", sa.DateTime(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["website_id"], ["websites.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("website_id", "normalized", name="uq_keywords_website_normalized"),
    )
    op.create_index(op.f("ix_keywords_website_id"), "keywords", ["website_id"], unique=False)

    op.create_table(
        "topic_keywords",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("keyword_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.ForeignKeyConstraint(["topic_id"], ["topics.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["keyword_id"], ["keywords.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("topic_id", "keyword_id", name="uq_topic_keywords_topic_keyword"),
    )
    op.create_index(op.f("ix_topic_keywords_topic_id"), "topic_keywords", ["topic_id"], unique=False)
    op.create_index(op.f("ix_topic_keywords_keyword_id"), "topic_keywords", ["keyword_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_topic_keywords_keyword_id"), table_name="topic_keywords")
    op.drop_index(op.f("ix_topic_keywords_topic_id"), table_name="topic_keywords")
    op.drop_table("topic_keywords")
    op.drop_index(op.f("ix_keywords_website_id"), table_name="keywords")
    op.drop_table("keywords")
