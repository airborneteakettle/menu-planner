"""The food log: day and week views, edits, and every way of adding food."""
import json
from datetime import timedelta

from flask import Blueprint, g, request

from app import ApiError, db
from app import history
from app.models import MACROS, DietGoal, FoodLog, SavedFood
from app.nutrition import scale_food
from app.routes import util
from app.routes.barcode import clean_code
from app.routes.foods import recipe_per_serving
from app.sync import today_for
from app.tandoor import TandoorError, client_for
from app.totals import is_counted, servings_of, totals

bp = Blueprint("log", __name__)


def as_dict(row):
    out = {k: getattr(row, k) for k in (
        "id", "meal_slot", "meal_moved", "source", "name", "tandoor_recipe_id", "tandoor_servings", "planned_servings",
        "eaten_servings", "status", "nutrition_source", "orphaned", "items", *MACROS)}
    out.update(date=row.date.isoformat(), servings=servings_of(row), counted=is_counted(row, g.user))
    return out


def rows_between(first, last):
    return FoodLog.query.filter(FoodLog.user_id == g.user.id, FoodLog.date >= first,
                                FoodLog.date <= last).order_by(FoodLog.date, FoodLog.id).all()


def current_goal():
    goal = DietGoal.query.filter_by(user_id=g.user.id).order_by(DietGoal.id.desc()).first()
    return goal.to_dict() if goal else None


def own_row(row_id):
    return FoodLog.query.filter_by(id=row_id, user_id=g.user.id).first_or_404()


@bp.get("")
def get_day():
    on = util.day(request.args.get("date"), today_for(g.user))
    rows = rows_between(on, on)
    return {"date": on.isoformat(), "entries": [as_dict(r) for r in rows],
            "totals": totals(rows, g.user), "goal": current_goal()}


@bp.get("/week")
def get_week():
    end = util.day(request.args.get("end"), today_for(g.user))
    start = end - timedelta(days=6)
    rows = rows_between(start, end)
    days = []
    for i in range(7):
        on = start + timedelta(days=i)
        todays = [r for r in rows if r.date == on]
        days.append({"date": on.isoformat(), "logged": any(is_counted(r, g.user) for r in todays),
                     **totals(todays, g.user)})
    logged = [d for d in days if d["logged"]]
    return {"days": days, "totals": totals(rows, g.user), "goal": current_goal(),
            "average_protein_g": round(sum(d["protein_g"] for d in logged) / len(logged), 1) if logged else None}


@bp.get("/recent")
def recent():
    """The newest foods from the history. Deleting a log entry leaves them here."""
    saved = SavedFood.query.filter_by(user_id=g.user.id) \
        .order_by(SavedFood.last_used_at.desc(), SavedFood.id.desc()).limit(25)
    return [history.as_dict(s) for s in saved]


@bp.delete("/recent/<int:saved_id>")
def forget(saved_id):
    """Take a food off Recent. The log is not touched."""
    saved = SavedFood.query.filter_by(id=saved_id, user_id=g.user.id).first_or_404()
    db.session.delete(saved)
    db.session.commit()
    return "", 204


@bp.patch("/<int:row_id>")
def update(row_id):
    row, data = own_row(row_id), util.body()
    if "eaten_servings" in data:
        row.eaten_servings = util.number(data["eaten_servings"], "eaten_servings", high=100, optional=True)
        row.status = "eaten" if row.eaten_servings is not None else "planned"
    if "status" in data:
        if data["status"] not in ("planned", "eaten", "skipped"):
            raise ApiError("status must be planned, eaten or skipped")
        row.status = data["status"]
    if "counted" in data:
        if row.source != "tandoor_shared":
            raise ApiError("Only shared meals can be counted or uncounted")
        row.counted = None if data["counted"] is None else bool(data["counted"])
    if "meal_slot" in data:
        row.meal_slot = util.slot(data["meal_slot"])
        row.meal_moved = True
    if row.source == "tandoor" and row.status == "eaten" and ("eaten_servings" in data or "status" in data):
        history.remember(row)
    db.session.commit()
    return as_dict(row)


@bp.delete("/<int:row_id>")
def delete(row_id):
    row = own_row(row_id)
    if row.tandoor_mealplan_id and not row.orphaned and row.date >= today_for(g.user) - timedelta(days=1):
        raise ApiError("This comes from your Tandoor meal plan. Skip it, or remove it in Tandoor.", 409)
    db.session.delete(row)
    db.session.commit()
    return "", 204


def add(data, spec=None, replaces=None, **fields):
    today = today_for(g.user)
    row = FoodLog(user_id=g.user.id, date=util.day(data.get("date"), today),
                  meal_slot=util.slot(data.get("meal_slot")), status="eaten", **fields)
    if row.date > today:
        row.status = "planned"
    db.session.add(row)
    db.session.flush()
    history.remember(row, spec, old_key=replaces)
    db.session.commit()
    return as_dict(row), 201


@bp.post("/quick")
def quick():
    data = util.body()
    name = str(data.get("name") or "").strip()[:200]
    if not name:
        raise ApiError("name is required")
    fdc_id = util.number(data.get("fdc_id"), "fdc_id", high=1e12, optional=True)
    return add(data, source="adhoc", name=name, nutrition_source="usda" if fdc_id else "manual",
               food_ref=str(int(fdc_id)) if fdc_id else None, planned_servings=1.0,
               **util.macros(data, required=("kcal",)))


@bp.post("/repeat")
def repeat():
    """Log a food from Recent again. Tandoor parts and barcodes are read fresh, not copied."""
    data = util.body()
    s = SavedFood.query.filter_by(id=int(util.number(data.get("id"), "id", high=1e12)),
                                  user_id=g.user.id).first_or_404()
    if s.source == "recipe":
        return log_recipe(data, s.tandoor_recipe_id, s.planned_servings, replaces=s.key)
    if s.spec and s.spec.get("barcode"):
        return log_barcode(data, s.spec["barcode"], s.spec.get("grams"), s.spec.get("servings"), replaces=s.key)
    if s.items:
        parts = [i for i in s.items if not i.get("extra")]
        extra = next((i["macros"] for i in s.items if i.get("extra")), {})
        return add(data, replaces=s.key, source="adhoc", planned_servings=s.planned_servings,
                   **compose({"name": s.name, "items": [as_item(i) for i in parts], "extra": extra}, least=0))
    return add(data, replaces=s.key, source=s.source if s.source == "barcode" else "adhoc", name=s.name,
               nutrition_source=s.nutrition_source, food_ref=s.food_ref, planned_servings=s.planned_servings,
               **{m: getattr(s, m) for m in MACROS})


def as_item(stored):
    """A stored ingredient as the dashboard would send it, so compose() reads Tandoor again."""
    if stored.get("tandoor_recipe_id") is not None:
        return {"tandoor_recipe_id": stored["tandoor_recipe_id"], "amount": stored["amount"]}
    if stored.get("tandoor_food_id") is not None:
        return {"tandoor_food_id": stored["tandoor_food_id"], "amount": stored["amount"], "unit": stored["unit"]}
    return {"name": stored["name"], "amount": stored["amount"], "unit": stored["unit"], "macros": stored["macros"]}


def tandoor_food_item(client, item):
    food_id = int(util.number(item.get("tandoor_food_id"), "tandoor_food_id", high=1e12))
    food = client.get(f"/api/food/{food_id}/")
    conversions = client.all("/api/unit-conversion/", food_id=food_id)
    if item.get("grams") is not None:
        amount, unit = util.number(item["grams"], "grams"), None
    else:
        amount = util.number(item.get("amount"), "amount")
        wanted = str(item.get("unit") or "").lower()
        known = [food.get("properties_food_unit")] + \
            [c[k] for c in conversions for k in ("base_unit", "converted_unit")]
        unit = None if wanted == "g" else next((u for u in known if u and u["name"].lower() == wanted), None)
        if unit is None and wanted != "g":
            raise ApiError(f"Unit '{wanted}' is not available for {food['name']}")
    return food["name"], amount, unit["name"] if unit else "g", scale_food(food, conversions, amount, unit)


def recipe_item(client, item):
    recipe_id = int(util.number(item["tandoor_recipe_id"], "tandoor_recipe_id", high=1e12))
    servings = util.number(item.get("amount", 1), "amount", low=0.01, high=100)
    info = recipe_per_serving(client, recipe_id)
    if info["kcal"] is None:
        raise ApiError(f"{info['name']} has incomplete nutrition in Tandoor")
    return info["name"], servings, "servings", \
        {m: info[m] * servings if info[m] is not None else None for m in MACROS}


def given_item(item):
    """A food from outside Tandoor. The dashboard sends the macros of the amount eaten."""
    if not isinstance(item["macros"], dict):
        raise ApiError("macros must be an object")
    return str(item.get("name") or "Food")[:200], util.number(item.get("amount"), "amount"), \
        str(item.get("unit") or "g")[:60], util.macros(item["macros"], required=("kcal",))


def compose(data, least=1):
    """Columns of one entry made of ingredients, plus optional macros typed by hand (`extra`).

    Each stored ingredient keeps its origin and the macros of its amount, so it can be edited later.
    """
    items = data.get("items")
    if not isinstance(items, list) or not least <= len(items) <= 30:
        raise ApiError(f"items must be a list of {least} to 30 foods")
    if not all(isinstance(i, dict) for i in items):
        raise ApiError("Each item must be an object")
    extra = data.get("extra") or {}
    if not isinstance(extra, dict):
        raise ApiError("extra must be an object")
    extra = util.macros(extra, required=() if items else ("kcal",))
    listed, client = [], None
    try:
        for item in items:
            if item.get("macros") is not None:
                name, amount, unit, macros = given_item(item)
                origin = {}
            else:
                client = client or client_for(g.user)
                key, read = ("tandoor_recipe_id", recipe_item) if item.get("tandoor_recipe_id") is not None \
                    else ("tandoor_food_id", tandoor_food_item)
                name, amount, unit, macros = read(client, item)
                origin = {key: int(item[key])}
            listed.append({"name": name, "amount": amount, "unit": unit, "kcal": macros["kcal"],
                           "macros": macros, **origin})
    except TandoorError as e:
        raise ApiError(str(e), 502)
    except ValueError as e:
        raise ApiError(str(e))
    if any(v is not None for v in extra.values()):
        listed.append({"name": "Added by hand", "amount": None, "unit": None, "kcal": extra["kcal"] or 0,
                       "macros": extra, "extra": True})
    total = {}
    for m in MACROS:  # unknown only if no part knows it
        known = [i["macros"][m] for i in listed if i["macros"][m] is not None]
        total[m] = sum(known) if known else None
    only_tandoor = bool(items) and all("tandoor_food_id" in i for i in listed)
    name = str(data.get("name") or "").strip() or ", ".join(i["name"] for i in listed)
    return {"name": name[:200], "items": listed if items else None, **total,
            "nutrition_source": "tandoor_food" if only_tandoor else "mixed" if items else "manual",
            "food_ref": json.dumps([i["tandoor_food_id"] for i in listed]) if only_tandoor else None}


@bp.post("/adhoc")
def adhoc():
    data = util.body()
    return add(data, source="adhoc", planned_servings=1.0, **compose(data))


@bp.put("/<int:row_id>")
def replace(row_id):
    """Change the label, meal, ingredients and typed macros. Date, servings and status stay."""
    row, data = own_row(row_id), util.body()
    if row.source != "adhoc" or row.tandoor_recipe_id or row.tandoor_mealplan_id:
        raise ApiError("Only entries you added by hand can be edited", 409)
    if not str(data.get("name") or "").strip():
        raise ApiError("name is required")
    fields = compose(data, least=0)
    old_key = history.row_key(row)
    row.meal_slot = util.slot(data.get("meal_slot", row.meal_slot))
    for key, value in fields.items():
        setattr(row, key, value)
    history.remember(row, old_key=old_key, used=False)
    db.session.commit()
    return as_dict(row)


@bp.post("/recipe")
def from_recipe():
    """A Tandoor recipe that was eaten without being on the meal plan."""
    data = util.body()
    recipe_id = int(util.number(data.get("tandoor_recipe_id"), "tandoor_recipe_id", high=1e12))
    servings = util.number(data.get("servings", 1), "servings", low=0.01, high=100)
    return log_recipe(data, recipe_id, servings)


def log_recipe(data, recipe_id, servings, replaces=None):
    info = recipe_per_serving(client_for(g.user), recipe_id)
    if info["kcal"] is None:
        raise ApiError(f"{info['name']} has incomplete nutrition in Tandoor")
    return add(data, replaces=replaces, source="adhoc", name=info["name"][:200], nutrition_source="tandoor",
               tandoor_recipe_id=recipe_id, planned_servings=servings, **{m: info[m] for m in MACROS})


@bp.post("/barcode")
def from_barcode():
    data = util.body()
    return log_barcode(data, data.get("barcode"), data.get("grams"), data.get("servings", 1))


def log_barcode(data, code, grams, servings, replaces=None):
    from app.off import lookup
    product = lookup(clean_code(code))
    if not product.found:
        raise ApiError("Unknown barcode. Use Quick add.", 404)
    if grams is not None:
        grams = util.number(grams, "grams", low=0.1)
        base, factor, servings = product.per_100g or {}, grams / 100, 1.0
        spec = {"barcode": product.barcode, "grams": grams}
    else:
        base, factor = product.per_serving or {}, 1.0
        servings = util.number(servings if servings is not None else 1, "servings", low=0.01, high=100)
        spec = {"barcode": product.barcode, "servings": servings}
    if base.get("kcal") is None:
        raise ApiError("No calories for that amount. Try the other amount type or Quick add.")
    values = {m: base[m] * factor if base.get(m) is not None else None for m in MACROS}
    return add(data, spec=spec, replaces=replaces, source="barcode", name=(product.name or product.barcode)[:200], food_ref=product.barcode,
               nutrition_source="off" if product.source == "off" else "manual", planned_servings=servings,
               **values)
