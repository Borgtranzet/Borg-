"""Create the BORJ Transit schema baseline without destructive changes.

Revision ID: 0001_baseline
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

from app.database import Base
from app import models  # noqa: F401 — register all mapped tables

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    # Creates missing tables on a fresh database; does not drop or rewrite existing rows.
    Base.metadata.create_all(bind=bind)

    inspector = inspect(bind)
    if "cards" in inspector.get_table_names():
        columns = {column["name"] for column in inspector.get_columns("cards")}
        if "card_number" not in columns:
            op.add_column("cards", sa.Column("card_number", sa.String(), nullable=True))

        indexes = {index["name"] for index in inspect(bind).get_indexes("cards")}
        if "ix_cards_card_number" not in indexes:
            op.create_index("ix_cards_card_number", "cards", ["card_number"], unique=True)


def downgrade() -> None:
    # Deliberately non-destructive: dropping financial/operational tables is not a safe rollback.
    raise RuntimeError(
        "BORJ baseline downgrade is disabled. Restore a verified database backup instead."
    )
