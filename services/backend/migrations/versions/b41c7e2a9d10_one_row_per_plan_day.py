"""One food_log row per meal plan entry per day, so multi-day entries count every day.

Revision ID: b41c7e2a9d10
Revises: 9d9c130a652b
"""
from alembic import op

revision = "b41c7e2a9d10"
down_revision = "9d9c130a652b"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("food_log") as batch:
        batch.drop_constraint("uq_log_mealplan", type_="unique")
        batch.create_unique_constraint("uq_log_mealplan", ["user_id", "tandoor_mealplan_id", "date"])


def downgrade():
    with op.batch_alter_table("food_log") as batch:
        batch.drop_constraint("uq_log_mealplan", type_="unique")
        batch.create_unique_constraint("uq_log_mealplan", ["user_id", "tandoor_mealplan_id"])
