"""The food log: day and week views, edits, and every way of adding food."""
import json
from datetime import timedelta

from flask import Blueprint, g, request

from app import ApiError, db
from app.models import MACROS, DietGoal, FoodLog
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
        "id", "meal_slot", "source", "name", "tandoor_recipe_id", "tandoor_servings", "planned_servings",
        "eaten_servings", "status", "nutrition_source", "orphaned", *MACROS)}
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
    """The newest distinct items the user logged by hand or ate from a plan."""
    rows = FoodLog.query.filter(FoodLog.user_id == g.user.id, FoodLog.kcal.isnot(None),
                                FoodLog.date <= today_for(g.user), FoodLog.status != "skipped",
                                FoodLog.source != "tandoor_shared") \
        .order_by(FoodLog.date.desc(), FoodLog.id.desc()).limit(300)
    seen = {}
    for r in rows:
        seen.setdefault((r.name.lower(), round(r.kcal)), as_dict(r))
    return list(seen.values())[:25]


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


def add(data, **fields):
    today = today_for(g.user)
    row = FoodLog(user_id=g.user.id, date=util.day(data.get("date"), today),
                  meal_slot=util.slot(data.get("meal_slot")), status="eaten", **fields)
    if row.date > today:
        row.status = "planned"
    db.session.add(row)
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
    data = util.body()
    old = own_row(int(util.number(data.get("id"), "id", high=1e12)))
    return add(data, source=old.source if old.source in ("adhoc", "barcode") else "adhoc", name=old.name,
               nutrition_source=old.nutrition_source, food_ref=old.food_ref,
               tandoor_recipe_id=old.tandoor_recipe_id, planned_servings=servings_of(old) or 1.0,
               **{m: getattr(old, m) for m in MACROS})


@bp.post("/adhoc")
def adhoc():
    """One entry made of one or more Tandoor foods."""
    data = util.body()
    items = data.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 30:
        raise ApiError("items must be a list of 1 to 30 foods")
    client = client_for(g.user)
    parts, names, ids = [], [], []
    try:
        for item in items:
            if not isinstance(item, dict):
                raise ApiError("Each item must be an object")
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
                unit = None if wanted == "g" else next(
                    (u for u in known if u and u["name"].lower() == wanted), None)
                if unit is None and wanted != "g":
                    raise ApiError(f"Unit '{wanted}' is not available for {food['name']}")
            parts.append(scale_food(food, conversions, amount, unit))
            names.append(food["name"])
            ids.append(food_id)
    except TandoorError as e:
        raise ApiError(str(e), 502)
    except ValueError as e:
        raise ApiError(str(e))
    total = {m: None if any(p[m] is None for p in parts) else sum(p[m] for p in parts) for m in MACROS}
    name = str(data.get("name") or "").strip() or ", ".join(names)
    return add(data, source="adhoc", name=name[:200], nutrition_source="tandoor_food",
               food_ref=json.dumps(ids), planned_servings=1.0, **total)


@bp.post("/recipe")
def from_recipe():
    """A Tandoor recipe that was eaten without being on the meal plan."""
    data = util.body()
    recipe_id = int(util.number(data.get("tandoor_recipe_id"), "tandoor_recipe_id", high=1e12))
    servings = util.number(data.get("servings", 1), "servings", low=0.01, high=100)
    info = recipe_per_serving(client_for(g.user), recipe_id)
    if info["kcal"] is None:
        raise ApiError(f"{info['name']} has incomplete nutrition in Tandoor")
    return add(data, source="adhoc", name=info["name"][:200], nutrition_source="tandoor",
               tandoor_recipe_id=recipe_id, planned_servings=servings, **{m: info[m] for m in MACROS})


@bp.post("/barcode")
def from_barcode():
    from app.off import lookup
    data = util.body()
    product = lookup(clean_code(data.get("barcode")))
    if not product.found:
        raise ApiError("Unknown barcode. Use Quick add.", 404)
    if data.get("grams") is not None:
        grams = util.number(data["grams"], "grams", low=0.1)
        base, factor, servings = product.per_100g or {}, grams / 100, 1.0
    else:
        base, factor = product.per_serving or {}, 1.0
        servings = util.number(data.get("servings", 1), "servings", low=0.01, high=100)
    if base.get("kcal") is None:
        raise ApiError("No calories for that amount. Try the other amount type or Quick add.")
    values = {m: base[m] * factor if base.get(m) is not None else None for m in MACROS}
    return add(data, source="barcode", name=(product.name or product.barcode)[:200], food_ref=product.barcode,
               nutrition_source="off" if product.source == "off" else "manual", planned_servings=servings,
               **values)
