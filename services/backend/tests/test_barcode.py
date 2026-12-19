from datetime import timedelta

import pytest

from app import db, off
from app.models import BarcodeCache, utcnow
from tests.conftest import Client
from tests.fakes import Reply

FOUND = {"result": {"id": "product_found"}, "product": {
    "product_name": "Bar", "brands": "Acme", "serving_quantity": "40",
    "nutriments": {"energy-kcal_100g": 500, "proteins_100g": 20, "carbohydrates_100g": "50",
                   "fat_100g": 25, "fiber_100g": 5}}}
MISSING = {"result": {"id": "product_not_found"}, "status": "failure"}


@pytest.fixture
def api(monkeypatch):
    off._calls.clear()
    state = {"reply": Reply(200, FOUND), "calls": []}

    def get(url, **kw):
        state["calls"].append((url, kw))
        return state["reply"]
    monkeypatch.setattr(off.requests, "get", get)
    return state


def test_miss_then_hit(client, api):
    first = client.get("/api/barcode/0123456789012").json
    assert first["per_serving"]["kcal"] == 200 and first["per_100g"]["carbs_g"] == 50
    assert first["serving_g"] == 40 and first["brand"] == "Acme"
    assert client.get("/api/barcode/0123456789012").json == first
    url, kw = api["calls"][0]
    assert len(api["calls"]) == 1 and "/api/v3.4/product/" in url
    assert kw["headers"]["User-Agent"] and "nutriments" in kw["params"]["fields"]


def test_not_found_is_cached_one_day(client, api):
    api["reply"] = Reply(404, MISSING)
    assert client.get("/api/barcode/12345678").json["found"] is False
    row = db.session.get(BarcodeCache, "12345678")
    assert timedelta(hours=23) < row.expires_at - utcnow() <= timedelta(days=1)
    client.get("/api/barcode/12345678")
    assert len(api["calls"]) == 1


def test_manual_save_is_shared_and_logged(app, client, api):
    api["reply"] = Reply(404, MISSING)
    client.get("/api/barcode/12345678")
    saved = client.post("/api/barcode/12345678", json={"name": "Soup", "kcal": 120, "serving_g": 240})
    assert saved.json["source"] == "manual" and saved.json["per_100g"]["kcal"] == 50
    bob = Client(app, "bob")
    assert bob.get("/api/barcode/12345678").json["name"] == "Soup"
    r = bob.post("/api/log/barcode", json={"barcode": "12345678", "meal_slot": "lunch", "servings": 2}).json
    assert (r["source"], r["kcal"], r["servings"], r["nutrition_source"]) == ("barcode", 120, 2, "manual")
    g = bob.post("/api/log/barcode", json={"barcode": "12345678", "meal_slot": "lunch", "grams": 480}).json
    assert g["kcal"] == 240 and g["servings"] == 1
    assert len(api["calls"]) == 1


def test_bad_code_rate_limit_and_outage(client, api):
    assert client.get("/api/barcode/abc").status_code == 400
    api["reply"] = Reply(503, {})
    assert client.get("/api/barcode/1111111").status_code == 502
    assert db.session.get(BarcodeCache, "1111111") is None
    api["reply"] = Reply(200, FOUND)
    codes = [client.get(f"/api/barcode/{2000000 + i}").status_code for i in range(15)]
    assert codes[:14] == [200] * 14 and codes[14] == 429
