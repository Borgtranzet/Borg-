"""Create driver-to-bus assignment table.

Revision ID: 0002_driver_assignments
Revises: 0001_baseline
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_driver_assignments"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "driver_assignments" in inspector.get_table_names():
        return

    op.create_table(
        "driver_assignments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("driver_id", sa.Integer(), sa.ForeignKey("drivers.id"), nullable=False),
        sa.Column("bus_id", sa.Integer(), sa.ForeignKey("buses.id"), nullable=False),
        sa.Column("assigned_by", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("driver_id", name="uq_driver_assignments_driver_id"),
        sa.UniqueConstraint("bus_id", name="uq_driver_assignments_bus_id"),
    )
    op.create_index("ix_driver_assignments_id", "driver_assignments", ["id"], unique=False)
    op.create_index("ix_driver_assignments_driver_id", "driver_assignments", ["driver_id"], unique=True)
    op.create_index("ix_driver_assignments_bus_id", "driver_assignments", ["bus_id"], unique=True)


def downgrade() -> None:
    raise RuntimeError("BORJ driver assignments migration downgrade is disabled; restore a verified backup.")
