"""The foods a user has logged, kept apart from the log so that Recent survives deleting an entry.

One row per distinct food (`key`). Logging, editing and eating a plan entry update it; deleting a log
entry does not. Re-logging reads Tandoor foods and recipes fresh, and barcodes from the barcode cache.
"""
from app import db
from app.models import MACROS, SavedFood, utcnow

KEEP = 200
SOURCES = ("adhoc", "barcode", "tandoor")


def key_of(name, kcal, tandoor_recipe_id=None, items=None):
    if tandoor_recipe_id and not items:
        return f"recipe:{int(tandoor_recipe_id)}"  # recipes stay one row as their numbers change
    return f"{(name or '').strip().lower()}|{round(kcal or 0)}"


def row_key(row):
    return key_of(row.name, row.kcal, row.tandoor_recipe_id, row.items)


def worth_keeping(row):
    if row.source not in SOURCES or row.kcal is None or row.status == "skipped":
        return False
    return row.source != "tandoor" or row.status == "eaten"  # a plan entry counts once eaten


def remember(row, spec=None, old_key=None, used=True):
    """Add or refresh the history copy of a log row.

    `old_key`: the history row this one replaces (an edit, or a re-log whose fresh numbers differ).
    `used`: False for an edit, which changes the food but is not another meal of it.
    """
    if not worth_keeping(row):
        return None
    key = row_key(row)
    saved = SavedFood.query.filter_by(user_id=row.user_id, key=key).first()
    if old_key and old_key != key:
        previous = SavedFood.query.filter_by(user_id=row.user_id, key=old_key).first()
        if previous and not saved:
            saved, previous.key = previous, key
        elif previous:
            db.session.delete(previous)
    if saved is None:
        saved = SavedFood(user_id=row.user_id, key=key, use_count=0)
        db.session.add(saved)
    saved.name, saved.items, saved.spec = row.name, row.items, spec if spec is not None else saved.spec
    saved.source = "barcode" if row.source == "barcode" else "recipe" if key.startswith("recipe:") else "adhoc"
    saved.nutrition_source, saved.food_ref, saved.tandoor_recipe_id = \
        row.nutrition_source, row.food_ref, row.tandoor_recipe_id
    saved.planned_servings = row.eaten_servings or row.planned_servings or 1.0
    for m in MACROS:
        setattr(saved, m, getattr(row, m))
    if used:
        saved.use_count += 1
        saved.last_used_at = utcnow()
    db.session.flush()
    _trim(row.user_id)
    return saved


def _trim(user_id):
    old = SavedFood.query.filter_by(user_id=user_id).order_by(SavedFood.last_used_at.desc(), SavedFood.id.desc()) \
        .offset(KEEP).all()
    for s in old:
        db.session.delete(s)


def as_dict(s):
    return {"id": s.id, "name": s.name, "source": s.source, "servings": s.planned_servings,
            "items": s.items, "last_used_at": s.last_used_at.isoformat() + "Z", "use_count": s.use_count,
            **{m: getattr(s, m) for m in MACROS}}
