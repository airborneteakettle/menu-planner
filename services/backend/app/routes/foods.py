"""Search Tandoor's foods with the user's own token."""
import time

from flask import Blueprint, current_app, g, request

from app import ApiError
from app.nutrition import food_values, has_nutrition, units_for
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
        return units_for(food, client.all("/api/unit-conversion/", food_id=food_id))
    except TandoorError as e:
        raise ApiError(str(e), 502)
