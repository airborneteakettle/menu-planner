"""Recent becomes a history of foods (saved_food), kept when a log entry is deleted.

Filled once from the log: entries made by hand or from a barcode, and meal-plan entries
marked eaten. Imported meals from the old app and plans never eaten are left out.

Revision ID: f1a6d3b8c905
Revises: e5b9c2d7a614
"""
import json

import sqlalchemy as sa
from alembic import op

revision = "f1a6d3b8c905"
down_revision = "e5b9c2d7a614"
branch_labels = None
depends_on = None
MACROS = ("kcal", "protein_g", "carbs_g", "fat_g", "fiber_g")
KEEP = 200


def upgrade():
    op.create_table(
        "saved_food",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("key", sa.String(300), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("items", sa.JSON(), nullable=True),
        sa.Column("spec", sa.JSON(), nullable=True),
        *[sa.Column(m, sa.Float(), nullable=True) for m in MACROS],
        sa.Column("planned_servings", sa.Float(), nullable=False),
        sa.Column("nutrition_source", sa.String(16), nullable=False),
        sa.Column("food_ref", sa.String(500), nullable=True),
        sa.Column("tandoor_recipe_id", sa.Integer(), nullable=True),
        sa.Column("use_count", sa.Integer(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "key", name="uq_saved_food_key"),
    )
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT * FROM food_log WHERE kcal IS NOT NULL AND status != 'skipped' "
        "AND (source IN ('adhoc', 'barcode') OR (source = 'tandoor' AND status = 'eaten')) "
        "ORDER BY date, id")).mappings().all()
    saved = {}
    for r in rows:  # oldest first, so the newest copy of each food wins
        items = json.loads(r["items"]) if isinstance(r["items"], str) else r["items"]
        recipe_only = r["tandoor_recipe_id"] and not items
        key = f"recipe:{r['tandoor_recipe_id']}" if recipe_only else f"{r['name'].strip().lower()}|{round(r['kcal'])}"
        old = saved.get((r["user_id"], key))
        saved[(r["user_id"], key)] = {
            "user_id": r["user_id"], "key": key, "name": r["name"], "items": items, "spec": None,
            "source": "barcode" if r["source"] == "barcode" else "recipe" if recipe_only else "adhoc",
            **{m: r[m] for m in MACROS}, "planned_servings": r["eaten_servings"] or r["planned_servings"] or 1.0,
            "nutrition_source": r["nutrition_source"], "food_ref": r["food_ref"],
            "tandoor_recipe_id": r["tandoor_recipe_id"], "use_count": (old["use_count"] if old else 0) + 1,
            # The day it was eaten, not when the row last changed: imported rows all changed on import day.
            # The row id keeps the order within a day.
            "last_used_at": f"{r['date']} 12:00:00.{r['id'] % 1000000:06d}"}
    table = sa.table("saved_food", *[sa.column(c) for c in (
        "user_id", "key", "name", "items", "spec", "source", *MACROS, "planned_servings", "nutrition_source",
        "food_ref", "tandoor_recipe_id", "use_count", "last_used_at")])
    by_user = {}
    for s in saved.values():
        by_user.setdefault(s["user_id"], []).append(s)
    keep = [s for group in by_user.values() for s in sorted(group, key=lambda s: str(s["last_used_at"]))[-KEEP:]]
    for s in keep:
        s["items"] = json.dumps(s["items"]) if s["items"] is not None else None
    if keep:
        op.bulk_insert(table, keep)


def downgrade():
    op.drop_table("saved_food")
