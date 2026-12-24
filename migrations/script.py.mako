# ${message}
#
# Revision ID: ${up_revision}
# Revises: ${down_revision | comma,n}
# Create Date: ${create_date}

from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision = "${up_revision}"
down_revision = ${("'" + down_revision + "'") if down_revision else "None"}
branch_labels = ${branch_labels if branch_labels is not None else "None"}
depends_on = ${depends_on if depends_on is not None else "None"}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
