"""Search Tandoor's foods and recipes with the user's own token, and USDA for everything else."""
import time

from flask import Blueprint, current_app, g, request

from app import ApiError, usda
from app.nutrition import food_values, has_nutrition, recipe_macros, scale_food, units_for
from app.tandoor import TandoorError, client_for

bp = Blueprint("foods", __name__)
TTL = 600
_cache = {}


@bp.get("/search")
def search():
    q = request.args.get("q", "").strip()[:100]
    if len(q) < 2:
        return []
    client = client_for(g.user)
    key, now = (g.user.id, g.user.tandoor_token, q.lower()), time.monotonic()
    if key in _cache and now - _cache[key][0] < TTL:
        return _cache[key][1]
    try:
        # The parameter is `query`; Tandoor silently ignores `search`.
        data = client.get("/api/food/", query=q, page_size=20)
    except TandoorError as e:
        raise ApiError(str(e), 502)
    base = current_app.config["TANDOOR_PUBLIC_URL"]
    out = []
    for food in data["results"]:
        ok = has_nutrition(food)
        item = {"id": food["id"], "name": food["name"], "has_nutrition": ok}
        if ok:
            item.update(per_amount=food["properties_food_amount"],
                        per_unit=food["properties_food_unit"]["name"], **food_values(food))
        else:
            item["tandoor_link"] = f"{base}/edit/Food/{food['id']}"
        out.append(item)
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (now, out)
    return out


@bp.get("/<int:food_id>/units")
def units(food_id):
    client = client_for(g.user)
    try:
        food = client.get(f"/api/food/{food_id}/")
        if not has_nutrition(food):
            return []
        conversions = client.all("/api/unit-conversion/", food_id=food_id)
        known = {u["name"].lower(): u for u in [food["properties_food_unit"]]
                 + [c[k] for c in conversions for k in ("base_unit", "converted_unit")]}
        # With the macros of one unit, so the dashboard can show a running total.
        return [{**u, "macros": scale_food(food, conversions, 1,
                                           None if u["name"] == "g" else known[u["name"].lower()])}
                for u in units_for(food, conversions)]
    except TandoorError as e:
        raise ApiError(str(e), 502)


@bp.get("/recipes")
def recipes():
    q = request.args.get("q", "").strip()[:100]
    if len(q) < 2:
        return []
    try:
        data = client_for(g.user).get("/api/recipe/", query=q, page_size=10)
    except TandoorError as e:
        raise ApiError(str(e), 502)
    return [{"id": r["id"], "name": r["name"]} for r in data["results"]]


@bp.get("/recipes/<int:recipe_id>")
def recipe_info(recipe_id):
    """Macros for one serving; all null when Tandoor's numbers are incomplete."""
    return recipe_per_serving(client_for(g.user), recipe_id)


def recipe_per_serving(client, recipe_id):
    try:
        recipe = client.get(f"/api/recipe/{recipe_id}/")
        values = recipe_macros(recipe, client.all("/api/property-type/"))
    except TandoorError as e:
        raise ApiError(str(e), 404 if e.status == 404 else 502)
    return {"id": recipe_id, "name": recipe["name"], **values}


@bp.get("/usda")
def usda_search():
    q = request.args.get("q", "").strip()[:100]
    return usda.search(q) if len(q) >= 2 else []
