from datetime import timedelta

from app.models import User
from app.sync import today_for
from tests.conftest import Client


def test_log_in_oz_or_ml_totals_and_week(client):
    me = client.get("/api/me").json
    assert me["water_unit"] == "oz"
    today = me["today"]
    assert client.post("/api/water", json={"date": today, "amount": 16, "unit": "oz"}).status_code == 201
    assert client.post("/api/water", json={"date": today, "amount": 250}).json["ml"] == 250
    u = User.query.one()
    yday = (today_for(u) - timedelta(days=1)).isoformat()
    client.post("/api/water", json={"date": yday, "amount": 1000})
    out = client.get(f"/api/water?date={today}").json
    assert len(out["entries"]) == 2 and round(out["total_ml"]) == 723
    assert [round(d["ml"]) for d in out["week"]][-2:] == [1000, 723]
    assert round(out["average_ml"]) == 862


def test_rejects_bad_input_future_days_and_other_users_entries(app, client):
    today = client.get("/api/me").json["today"]
    tomorrow = (today_for(User.query.one()) + timedelta(days=1)).isoformat()
    assert client.post("/api/water", json={"date": tomorrow, "amount": 8, "unit": "oz"}).status_code == 400
    assert client.post("/api/water", json={"amount": 0}).status_code == 400
    assert client.post("/api/water", json={"amount": 8, "unit": "cups"}).status_code == 400
    assert client.post("/api/water", json={"amount": 6000}).status_code == 400
    mine = client.post("/api/water", json={"amount": 300}).json["id"]
    bob = Client(app, username="bob")
    assert bob.delete(f"/api/water/{mine}").status_code == 404
    assert client.delete(f"/api/water/{mine}").status_code == 204
    assert client.get("/api/water").json["entries"] == []


def test_goal_and_unit_setting(client):
    client.post("/api/goals", json={"calories_target": 2000, "water_ml_target": 2366})
    assert client.get("/api/goals/current").json["water_ml_target"] == 2366
    assert client.put("/api/settings", json={"water_unit": "ml"}).json["water_unit"] == "ml"
    assert client.put("/api/settings", json={"water_unit": "gal"}).status_code == 400
    assert client.get("/api/me").json["water_unit"] == "ml"
