import pytest

from app import usda
from app.models import FoodLog
from tests.fakes import Reply, recipe


def nutrients(**kw):
    return [{"nutrientId": int(k[1:]), "value": v} for k, v in kw.items()]


BANANA = {"fdcId": 1, "description": "Bananas, raw", "foodNutrients": nutrients(n1008=89, n1003=1.1, n1004=.3, n1005=22.8),
          "foodMeasures": [{"disseminationText": "1 medium", "gramWeight": 118},
                           {"disseminationText": "Quantity not specified", "gramWeight": 100}]}


@pytest.fixture
def fdc(app, monkeypatch):
    app.config["FDC_API_KEY"] = "k"
    state = {"reply": Reply(200, {"foods": [BANANA]}), "calls": []}

    def post(url, **kw):
        state["calls"].append((url, kw))
        return state["reply"]
    monkeypatch.setattr(usda.requests, "post", post)
    return state


def test_usda_search_works_without_tandoor(client, fdc):
    rows = client.get("/api/foods/usda?q=banana").json
    assert rows[0]["per_100g"]["kcal"] == 89 and rows[0]["per_100g"]["fiber_g"] is None
    assert [u["grams"] for u in rows[0]["units"]] == [1, 118]
    sent = [kw["json"]["dataType"] for _, kw in fdc["calls"]]
    assert len(sent) == 2 and usda.GENERIC in sent and usda.BRANDED in sent


def test_usda_parse():
    assert usda.parse({"fdcId": 2, "foodNutrients": nutrients(n1008=10)}) is None
    atwater = usda.parse({"fdcId": 3, "foodNutrients": nutrients(n2047=50, n2048=52, n1003=1, n1004=0, n1005=2)})
    assert atwater["per_100g"]["kcal"] == 52


def test_usda_errors(client, fdc, app):
    fdc["reply"] = Reply(429, {})
    assert client.get("/api/foods/usda?q=banana").status_code == 502
    app.config["FDC_API_KEY"] = ""
    assert client.get("/api/foods/usda?q=banana").status_code == 503


def test_usda_food_is_logged_with_its_origin(client):
    r = client.post("/api/log/quick", json={"name": "Bananas, raw", "kcal": 105, "fdc_id": 1, "meal_slot": "snack"})
    assert r.status_code == 201 and r.json["nutrition_source"] == "usda"
    assert FoodLog.query.one().food_ref == "1"


def test_log_a_recipe(client, make_user, tandoor):
    make_user()
    assert client.get("/api/foods/recipes?q=rec").json == [{"id": 1, "name": "Recipe 1"}]
    assert client.get("/api/foods/recipes/1").json["kcal"] == 500
    r = client.post("/api/log/recipe", json={"tandoor_recipe_id": 1, "servings": 1.5, "meal_slot": "lunch"})
    assert r.status_code == 201 and (r.json["kcal"], r.json["servings"]) == (500, 1.5)
    assert client.get("/api/log").json["totals"]["kcal"] == 750
    tandoor.recipes[2] = recipe(2, missing=True)
    assert client.post("/api/log/recipe", json={"tandoor_recipe_id": 2, "meal_slot": "lunch"}).status_code == 400
    assert client.get("/api/foods/recipes/99").status_code == 404


def test_labelled_entry_from_ingredients_and_typed_macros(client, make_user, tandoor):
    make_user()
    r = client.post("/api/log/adhoc", json={
        "name": "My wrap", "meal_slot": "lunch", "extra": {"kcal": 50, "fiber_g": 2},
        "items": [{"tandoor_food_id": 5, "amount": 100, "unit": "g"},
                  {"tandoor_recipe_id": 1, "amount": 0.5},
                  {"name": "Tortilla", "amount": 1, "unit": "piece", "macros": {"kcal": 120, "protein_g": 3}}]})
    assert r.status_code == 201
    assert (r.json["name"], r.json["kcal"], r.json["fiber_g"]) == ("My wrap", 166 + 250 + 120 + 50, 2)
    assert r.json["protein_g"] == 32 + 12.5 + 3 and r.json["nutrition_source"] == "mixed"
    assert [(i["name"], i["kcal"]) for i in r.json["items"]] == [
        ("Chicken Breast", 166), ("Recipe 1", 250), ("Tortilla", 120), ("Added by hand", 50)]
    saved = client.get("/api/log/recent").json[0]
    assert saved["name"] == "My wrap"
    again = client.post("/api/log/repeat", json={"id": saved["id"], "meal_slot": "dinner"}).json
    assert again["items"] == r.json["items"] and again["kcal"] == r.json["kcal"]


def test_outside_ingredients_need_no_tandoor(client):
    item = {"name": "Rice", "amount": 100, "unit": "g", "macros": {"kcal": 130}}
    ok = client.post("/api/log/adhoc", json={"name": "Bowl", "meal_slot": "lunch", "items": [item]})
    assert ok.status_code == 201 and ok.json["kcal"] == 130
    for bad in ({**item, "macros": {"kcal": "x"}}, {**item, "macros": {}}, {**item, "macros": 5}, "rice"):
        assert client.post("/api/log/adhoc", json={"meal_slot": "lunch", "items": [bad]}).status_code == 400


def test_units_carry_the_macros_of_one(client, make_user, tandoor):
    make_user()
    assert client.get("/api/foods/5/units").json[0]["macros"]["kcal"] == 1.66


def test_edit_an_entry(client, make_user, tandoor, app):
    make_user()
    rice = {"name": "Rice", "amount": 100, "unit": "g", "macros": {"kcal": 130}}
    made = client.post("/api/log/adhoc", json={"name": "Bowl", "meal_slot": "lunch", "extra": {"kcal": 10},
                                               "items": [{"tandoor_food_id": 5, "amount": 100, "unit": "g"}, rice]}).json
    assert made["items"][0]["tandoor_food_id"] == 5 and made["items"][0]["macros"]["protein_g"] == 32
    url = f"/api/log/{made['id']}"
    client.patch(url, json={"eaten_servings": 2})
    r = client.put(url, json={"name": "Big bowl", "meal_slot": "dinner",
                              "items": [{"tandoor_food_id": 5, "amount": 200, "unit": "g"}]}).json
    assert (r["name"], r["meal_slot"], r["kcal"], r["servings"], len(r["items"])) == ("Big bowl", "dinner", 332, 2, 1)
    assert client.get("/api/log").json["totals"]["kcal"] == 664 and r["date"] == made["date"]
    # All ingredients removed: the typed macros are the entry, and calories are then required.
    assert client.put(url, json={"name": "x", "items": [], "extra": {}}).status_code == 400
    r = client.put(url, json={"name": "Typed", "items": [], "extra": {"kcal": 90}}).json
    assert (r["kcal"], r["protein_g"], r["items"], r["nutrition_source"]) == (90, None, None, "manual")
    assert client.put(url, json={"name": " ", "items": [rice]}).status_code == 400


def test_only_own_handmade_entries_can_be_edited(client, make_user, tandoor, app):
    make_user()
    body = {"name": "x", "items": [], "extra": {"kcal": 1}}
    recipe_row = client.post("/api/log/recipe", json={"tandoor_recipe_id": 1, "meal_slot": "lunch"}).json
    assert client.put(f"/api/log/{recipe_row['id']}", json=body).status_code == 409
    mine = client.post("/api/log/quick", json={"name": "A", "kcal": 5, "meal_slot": "lunch"}).json
    from tests.conftest import Client
    assert Client(app, "bob").put(f"/api/log/{mine['id']}", json=body).status_code == 404
