from datetime import date

from app import db
from app.models import FoodLog
from app.sync import today_for
from app.totals import totals
from tests.fakes import CUP, G, PCS, food


def row(user, **kw):
    base = dict(user_id=user.id, date=date(2026, 1, 1), meal_slot="lunch", source="adhoc", name="x",
                kcal=100, protein_g=10)
    r = FoodLog(**{**base, **kw})
    db.session.add(r)
    db.session.commit()
    return r


def test_totals(app, make_user):
    u = make_user()
    rows = [row(u, planned_servings=2), row(u, planned_servings=4, eaten_servings=0.5),
            row(u, status="skipped"), row(u, eaten_servings=0), row(u, kcal=None, protein_g=None),
            row(u, source="tandoor_shared"), row(u, source="tandoor_shared", counted=True)]
    assert totals(rows, u)["kcal"] == 100 * (2 + 0.5 + 1)
    u.count_shared_meals = True
    assert totals(rows, u)["kcal"] == 450
    rows[5].counted = False
    assert totals(rows, u)["kcal"] == 350


def test_day_and_week_agree(client, app):
    client.get("/api/me")
    client.post("/api/log/quick", json={"name": "A", "kcal": 250, "protein_g": 20, "meal_slot": "lunch"})
    day, week = client.get("/api/log").json, client.get("/api/log/week").json
    assert day["totals"]["kcal"] == week["totals"]["kcal"] == 250
    assert week["average_protein_g"] == 20 and len(week["days"]) == 7


def adhoc(client, **item):
    return client.post("/api/log/adhoc", json={"meal_slot": "dinner", "items": [{"tandoor_food_id": 5, **item}]})


def test_food_scaling_grams_and_units(client, make_user, tandoor):
    make_user()
    r = adhoc(client, grams=150)
    assert r.status_code == 201
    assert r.json["kcal"] == 166 * 1.5 and r.json["protein_g"] == 48
    assert r.json["source"] == "adhoc" and r.json["nutrition_source"] == "tandoor_food"
    assert r.json["fiber_g"] is None

    tandoor.conversions = [{"base_amount": 1, "base_unit": PCS, "converted_amount": 174, "converted_unit": G},
                           {"base_amount": 1, "base_unit": CUP, "converted_amount": 140, "converted_unit": G}]
    assert adhoc(client, amount=2, unit="pcs").json["kcal"] == __import__("pytest").approx(166 * 3.48)
    assert adhoc(client, amount=1, unit="cup").json["kcal"] == __import__("pytest").approx(166 * 1.4)
    assert [u["name"] for u in client.get("/api/foods/5/units").json] == ["g", "pcs", "cup"]
    assert adhoc(client, amount=1, unit="jar").status_code == 400


def test_several_foods_make_one_row(client, make_user, tandoor):
    make_user()
    tandoor.foods[6] = {**food(6, kcal=50), "name": "Rice"}
    r = client.post("/api/log/adhoc", json={"meal_slot": "dinner", "items": [
        {"tandoor_food_id": 5, "grams": 100}, {"tandoor_food_id": 6, "grams": 200}]})
    assert r.json["kcal"] == 266 and r.json["name"] == "Chicken Breast, Rice"
    assert FoodLog.query.count() == 1


def test_search_flags_missing_nutrition_and_uses_query_parameter(client, make_user, tandoor):
    make_user()
    tandoor.foods[7] = {"id": 7, "name": "Mystery", "properties": [], "properties_food_amount": 100,
                        "properties_food_unit": None}
    out = client.get("/api/foods/search?q=chi").json
    assert out[0]["has_nutrition"] and out[0]["per_amount"] == 100 and out[0]["kcal"] == 166
    assert out[1]["has_nutrition"] is False and out[1]["tandoor_link"].endswith("/edit/Food/7")
    client.get("/api/foods/search?q=chi")
    calls = [c for c in tandoor.calls if c[0] == "/api/food/"]
    assert len(calls) == 1 and calls[0][1]["query"] == "chi"


def test_plan_rows_cannot_be_deleted_and_today_defaults(client, make_user):
    u = make_user()
    r = row(u, date=today_for(u), source="tandoor", tandoor_mealplan_id=9)
    assert client.delete(f"/api/log/{r.id}").status_code == 409
    assert client.patch(f"/api/log/{r.id}", json={"eaten_servings": 2}).json["status"] == "eaten"
    assert client.patch(f"/api/log/{r.id}", json={"counted": True}).status_code == 400
    assert client.patch(f"/api/log/{r.id}", json={"eaten_servings": -1}).status_code == 400
    moved = client.patch(f"/api/log/{r.id}", json={"meal_slot": "snack"}).json
    assert (moved["meal_slot"], moved["meal_moved"]) == ("snack", True)
    assert client.patch(f"/api/log/{r.id}", json={"meal_slot": "brunch"}).status_code == 400
