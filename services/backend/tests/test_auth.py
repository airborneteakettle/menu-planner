import pytest

from app.config import ConfigError, load
from app.models import User
from tests.conftest import ENV, Client


def test_trusted_ip_accepted_and_user_created_once(app, client):
    me = client.get("/api/me")
    assert me.status_code == 200
    assert me.json["username"] == "ann" and me.json["tandoor_linked"] is False
    assert me.json["timezone"] == "America/Chicago" and me.json["count_shared_meals"] is False
    client.get("/api/me")
    assert User.query.count() == 1


def test_other_ip_rejected_even_with_headers_and_forwarded_for(app):
    attacker = Client(app, ip="10.0.0.99")
    headers = {**attacker.headers, "X-Forwarded-For": "10.0.0.2"}
    assert attacker.get("/api/me", headers=headers).status_code == 401
    assert User.query.count() == 0


def test_outside_allowed_group_rejected(app):
    assert Client(app, groups="guest").get("/api/me").status_code == 401
    assert Client(app, groups="").get("/api/me").status_code == 401
    assert Client(app, groups="guest,admins").get("/api/me").status_code == 200


def test_writes_need_the_csrf_header(client):
    headers = {k: v for k, v in client.headers.items() if k != "X-Requested-With"}
    assert client.post("/api/weight", json={}, headers=headers).status_code == 403


def test_users_cannot_touch_each_others_rows(app, client):
    row = client.post("/api/log/quick", json={"name": "Toast", "kcal": 100, "meal_slot": "snack"}).json
    bob = Client(app, "bob")
    assert bob.patch(f"/api/log/{row['id']}", json={"status": "skipped"}).status_code == 404
    assert bob.delete(f"/api/log/{row['id']}").status_code == 404


@pytest.mark.parametrize("change", [
    {"SECRET_KEY": ""}, {"TOKEN_ENCRYPTION_KEY": ""}, {"TRUSTED_PROXY_IPS": ""}, {"ALLOWED_GROUP": ""},
    {"TRUSTED_PROXY_IPS": "0.0.0.0/0"}, {"TOKEN_ENCRYPTION_KEY": "short"},
    {"DEV_REMOTE_USER": "x", "FLASK_ENV": "production"}, {"DEV_REMOTE_USER": "x"},
])
def test_refuses_to_start(change):
    with pytest.raises(ConfigError):
        load({**ENV, **change})


def test_dev_user_allowed_in_development():
    assert load({**ENV, "DEV_REMOTE_USER": "x", "FLASK_ENV": "development"})["DEV_REMOTE_USER"] == "x"
