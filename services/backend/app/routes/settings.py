from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Blueprint, current_app, g

from app import ApiError, db
from app.crypto import encrypt
from app.models import FoodLog, MealTypeMap
from app.routes import util
from app.sync import guess_slot, sync_user
from app.tandoor import Tandoor, TandoorError, client_for

bp = Blueprint("settings", __name__)


@bp.put("")
def update():
    data = util.body()
    if "timezone" in data:
        try:
            ZoneInfo(str(data["timezone"]))
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise ApiError("Unknown time zone")
        g.user.timezone = data["timezone"]
    if "count_shared_meals" in data:
        g.user.count_shared_meals = bool(data["count_shared_meals"])
    if "water_unit" in data:
        if data["water_unit"] not in ("oz", "ml"):
            raise ApiError("water_unit must be oz or ml")
        g.user.water_unit = data["water_unit"]
    db.session.commit()
    return {"timezone": g.user.timezone, "count_shared_meals": g.user.count_shared_meals,
            "water_unit": g.user.water_unit}


@bp.put("/tandoor-token")
def link_token():
    token = str(util.body().get("token") or "").strip()
    if not token or len(token) > 500 or not token.isascii():
        raise ApiError("Paste a Tandoor API token")
    try:
        tandoor_id = Tandoor(current_app.config["TANDOOR_URL"], token).user_id()
    except TandoorError as e:
        raise ApiError(str(e))
    if g.user.tandoor_user_id not in (None, tandoor_id):
        # A different Tandoor account: its plan rows and mapping no longer apply.
        FoodLog.query.filter(FoodLog.user_id == g.user.id, FoodLog.tandoor_mealplan_id.isnot(None)) \
            .update({"tandoor_mealplan_id": None, "orphaned": True})
        MealTypeMap.query.filter_by(user_id=g.user.id).delete()
    g.user.tandoor_token, g.user.tandoor_user_id = encrypt(token), tandoor_id
    db.session.commit()
    return {"tandoor_linked": True, "sync": sync_user(g.user)}


@bp.delete("/tandoor-token")
def unlink_token():
    g.user.tandoor_token = None
    db.session.commit()
    return "", 204


@bp.get("/meal-types")
def meal_types():
    try:
        types = client_for(g.user).all("/api/meal-type/")
    except TandoorError as e:
        raise ApiError(str(e), 502)
    mapped = {m.tandoor_meal_type_id: m.meal_slot for m in MealTypeMap.query.filter_by(user_id=g.user.id)}
    return [{"id": t["id"], "name": t["name"], "meal_slot": mapped.get(t["id"]) or guess_slot(t["name"])}
            for t in types]


@bp.put("/meal-types")
def save_meal_types():
    items = util.body().get("mapping")
    if not isinstance(items, list) or len(items) > 50:
        raise ApiError("mapping must be a list")
    rows = [MealTypeMap(user_id=g.user.id, meal_slot=util.slot(i.get("meal_slot")),
                        tandoor_meal_type_id=int(util.number(i.get("id"), "id", high=1e12)),
                        name=str(i.get("name") or "")[:100]) for i in items if isinstance(i, dict)]
    MealTypeMap.query.filter_by(user_id=g.user.id).delete()
    db.session.add_all(rows)
    db.session.commit()
    return {"sync": sync_user(g.user)}
