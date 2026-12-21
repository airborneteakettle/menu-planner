"""Remember that the user moved an entry to another meal, so the sync keeps it there.

Revision ID: d3e8a1c4f702
Revises: c7d20f5b3e81
"""
import sqlalchemy as sa
from alembic import op

revision = "d3e8a1c4f702"
down_revision = "c7d20f5b3e81"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("food_log", sa.Column("meal_moved", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    with op.batch_alter_table("food_log") as batch:
        batch.drop_column("meal_moved")
