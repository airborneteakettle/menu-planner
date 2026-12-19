"""One-off import of the old Menu Planner database. The old file is opened read-only."""
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

from app import db
from app.cli import LEGACY
from app.models import MACROS, DietGoal, FoodLog, User, WeightEntry

OLD = {"kcal": "calories", "protein_g": "protein_g", "carbs_g": "carbs_g", "fat_g": "fat_g",
       "fiber_g": "fiber_g"}
SLOTS = ("breakfast", "lunch", "dinner")


def _rows(conn, table):
    return [dict(r) for r in conn.execute(f'SELECT * FROM "{table}"')]


def export_recipes(conn, path):
    recipes = _rows(conn, "recipe")
    ingredients, tags = {}, {}
    for i in _rows(conn, "ingredient"):
        ingredients.setdefault(i["recipe_id"], []).append(i)
    names = {t["id"]: t["name"] for t in _rows(conn, "tag")}
    for t in _rows(conn, "recipe_tags"):
        tags.setdefault(t["recipe_id"], []).append(names.get(t["tag_id"]))
    ratings = _rows(conn, "recipe_rating")
    for r in recipes:
        r["ingredients"] = ingredients.get(r["id"], [])
        r["tags"] = tags.get(r["id"], [])
        r["ratings"] = [x for x in ratings if x["recipe_id"] == r["id"]]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(recipes, indent=2, default=str))
    return {r["id"]: r for r in recipes}


def migrate(old_db, export_path):
    if User.query.first() or FoodLog.query.first():
        raise SystemExit("The new database is not empty. Migrate into a fresh one.")
    conn = sqlite3.connect(Path(old_db).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    report = {}
    try:
        recipes = export_recipes(conn, Path(export_path))
        report["recipes exported"] = len(recipes)

        ids = {}
        for u in _rows(conn, "user"):
            user = User(authelia_username=LEGACY + u["username"], email=u["email"], display_name=u["username"])
            db.session.add(user)
            db.session.flush()
            ids[u["id"]] = user.id
        report["users"] = len(ids)

        skipped = {"goals": 0, "weights": 0, "entries": 0}
        for g in sorted(_rows(conn, "diet_goal"), key=lambda r: r["id"]):
            if g["user_id"] not in ids:
                skipped["goals"] += 1
                continue
            fields = {k: g.get(k) for k in ("calories_target", "protein_g_target", "carbs_g_target",
                                            "fat_g_target", "fiber_g_target", "goal_weight", "notes")}
            created = date.fromisoformat(g["created_at"][:10]) if g["created_at"] else None
            db.session.add(DietGoal(user_id=ids[g["user_id"]], created_at=created, **fields))
        for w in _rows(conn, "weight_entry"):
            if w["user_id"] not in ids:
                skipped["weights"] += 1
                continue
            made = datetime.fromisoformat(w["created_at"]) if w["created_at"] else None
            db.session.add(WeightEntry(user_id=ids[w["user_id"]], date=date.fromisoformat(w["date"]),
                                       weight=w["weight"], created_at=made))

        shares = {}
        for s in _rows(conn, "menu_entry_share"):
            shares.setdefault(s["entry_id"], set()).add(s["user_id"])
        copied = 0
        for e in _rows(conn, "menu_entry"):
            # The old app counted a shared entry for the owner and each recipient.
            people = [p for p in {e["user_id"], *shares.get(e["id"], ())} if p in ids]
            recipe = recipes.get(e["recipe_id"])
            if not people or (e["recipe_id"] is not None and recipe is None):
                skipped["entries"] += 1
                continue
            if recipe:
                values = {m: recipe.get(OLD[m]) for m in MACROS}
                source, name, how = "legacy", recipe["name"], "tandoor"
            else:
                values = {m: e.get("adhoc_" + OLD[m]) for m in MACROS}  # stored per serving
                source, name, how = "adhoc", e["adhoc_name"] or "Ad hoc meal", "manual"
            meal = (e["meal_type"] or "").lower()
            for person in people:
                db.session.add(FoodLog(
                    user_id=ids[person], date=date.fromisoformat(e["date"]),
                    meal_slot=meal if meal in SLOTS else "snack", source=source, name=name[:200],
                    planned_servings=e["servings"] or 1.0, status="planned",
                    nutrition_source=how if values["kcal"] is not None else "missing", **values))
                copied += 1
        report["food_log rows"] = copied
        report["skipped (no owner or recipe)"] = skipped
        db.session.commit()
    finally:
        conn.close()
    return report
