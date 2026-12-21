"""Water: one row per drink, a daily goal, and the unit to show it in.

Revision ID: e5b9c2d7a614
Revises: d3e8a1c4f702
"""
import sqlalchemy as sa
from alembic import op

revision = "e5b9c2d7a614"
down_revision = "d3e8a1c4f702"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "water_entry",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("ml", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_water_user_date", "water_entry", ["user_id", "date"])
    op.add_column("diet_goal", sa.Column("water_ml_target", sa.Float(), nullable=True))
    op.add_column("user", sa.Column("water_unit", sa.String(2), nullable=False, server_default="oz"))


def downgrade():
    with op.batch_alter_table("user") as batch:
        batch.drop_column("water_unit")
    with op.batch_alter_table("diet_goal") as batch:
        batch.drop_column("water_ml_target")
    op.drop_index("ix_water_user_date", "water_entry")
    op.drop_table("water_entry")
