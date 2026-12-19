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
