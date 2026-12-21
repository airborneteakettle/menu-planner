from app import db
from app.history import KEEP
from app.models import FoodLog, SavedFood
from tests.fakes import recipe


def names(client):
    return [r["name"] for r in client.get("/api/log/recent").json]


def test_deleting_an_entry_keeps_it_in_recent_and_x_removes_it(client, make_user):
    make_user()
    r = client.post("/api/log/quick", json={"name": "Shake", "kcal": 180, "meal_slot": "snack"}).json
    assert client.delete(f"/api/log/{r['id']}").status_code == 204
    assert names(client) == ["Shake"]
    saved = client.get("/api/log/recent").json[0]
    again = client.post("/api/log/repeat", json={"id": saved["id"], "meal_slot": "lunch"}).json
    assert (again["name"], again["kcal"], again["meal_slot"]) == ("Shake", 180, "lunch")
    assert client.get("/api/log/recent").json[0]["use_count"] == 2
    assert client.delete(f"/api/log/recent/{saved['id']}").status_code == 204
    assert names(client) == [] and FoodLog.query.count() == 1  # the log is untouched


def test_relogging_reads_tandoor_fresh(client, make_user, tandoor):
    make_user()
    client.post("/api/log/recipe", json={"tandoor_recipe_id": 1, "servings": 2, "meal_slot": "dinner"})
    food = client.post("/api/log/adhoc", json={"name": "Chicken bowl", "meal_slot": "lunch",
                                               "items": [{"tandoor_food_id": 5, "amount": 100, "unit": "g"},
                                                         {"name": "Sauce", "amount": 1, "unit": "tbsp",
                                                          "macros": {"kcal": 50}}]}).json
    assert food["kcal"] == 216
    tandoor.recipes[1] = recipe(1, kcal=4000, updated="v2")
    tandoor.foods[5]["properties"][0]["property_amount"] = 200.0
    from app.routes import foods
    foods._cache.clear()
    by_name = {r["name"]: r for r in client.get("/api/log/recent").json}
    r1 = client.post("/api/log/repeat", json={"id": by_name["Recipe 1"]["id"], "meal_slot": "dinner"}).json
    assert (r1["kcal"], r1["servings"]) == (1000, 2)
    r2 = client.post("/api/log/repeat", json={"id": by_name["Chicken bowl"]["id"], "meal_slot": "lunch"}).json
    assert r2["kcal"] == 250
    assert sorted(names(client)) == ["Chicken bowl", "Recipe 1"]  # still one row each


def test_relog_fails_cleanly_when_tandoor_is_down(client, make_user, tandoor):
    make_user()
    client.post("/api/log/recipe", json={"tandoor_recipe_id": 1, "meal_slot": "dinner"})
    tandoor.down = True
    from app.routes import foods
    foods._cache.clear()
    saved = client.get("/api/log/recent").json[0]
    assert client.post("/api/log/repeat", json={"id": saved["id"], "meal_slot": "dinner"}).status_code == 502


def test_edit_updates_history_and_barcode_relog_uses_corrections(client, make_user, monkeypatch):
    make_user()
    r = client.post("/api/log/adhoc", json={"name": "Wrap", "meal_slot": "lunch",
                                            "items": [{"name": "Tortilla", "amount": 1, "unit": "pc", "macros": {"kcal": 100}}]}).json
    client.put(f"/api/log/{r['id']}", json={"name": "Wrap", "items": [
        {"name": "Tortilla", "amount": 1, "unit": "pc", "macros": {"kcal": 120}}]})
    rows = client.get("/api/log/recent").json
    assert [(x["name"], x["kcal"], x["use_count"]) for x in rows] == [("Wrap", 120, 1)]
    client.post("/api/barcode/012345678905", json={"name": "Milk", "kcal": 240, "fat_g": 24, "per": "serving"})
    client.post("/api/log/barcode", json={"barcode": "012345678905", "servings": 1, "meal_slot": "snack"})
    client.post("/api/barcode/012345678905", json={"name": "Milk", "kcal": 30, "fat_g": 2, "per": "serving"})
    milk = next(x for x in client.get("/api/log/recent").json if x["name"] == "Milk")
    again = client.post("/api/log/repeat", json={"id": milk["id"], "meal_slot": "snack"}).json
    assert (again["kcal"], again["fat_g"]) == (30, 2)
    assert [x["name"] for x in client.get("/api/log/recent").json].count("Milk") == 1


def test_plan_entry_joins_recent_once_eaten_and_others_are_private(app, client, make_user):
    from tests.conftest import Client
    u = make_user()
    row = FoodLog(user_id=u.id, date=__import__("datetime").date(2026, 1, 1), meal_slot="dinner", source="tandoor",
                  name="Recipe 1", tandoor_recipe_id=1, tandoor_mealplan_id=7, kcal=500)
    db.session.add(row)
    db.session.commit()
    assert names(client) == []
    client.patch(f"/api/log/{row.id}", json={"eaten_servings": 1})
    assert names(client) == ["Recipe 1"]
    assert Client(app, username="bob").get("/api/log/recent").json == []
    saved = SavedFood.query.one()
    assert Client(app, username="bob").delete(f"/api/log/recent/{saved.id}").status_code == 404


def test_history_is_capped(client, make_user):
    make_user()
    for i in range(KEEP + 3):
        client.post("/api/log/quick", json={"name": f"Food {i}", "kcal": 100, "meal_slot": "snack"})
    assert SavedFood.query.count() == KEEP
    assert names(client)[0] == f"Food {KEEP + 2}"
