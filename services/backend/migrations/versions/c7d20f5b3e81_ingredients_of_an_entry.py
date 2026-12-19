"""Keep the ingredient list of an entry made from several foods.

Revision ID: c7d20f5b3e81
Revises: b41c7e2a9d10
"""
import sqlalchemy as sa
from alembic import op

revision = "c7d20f5b3e81"
down_revision = "b41c7e2a9d10"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("food_log", sa.Column("items", sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table("food_log") as batch:
        batch.drop_column("items")
