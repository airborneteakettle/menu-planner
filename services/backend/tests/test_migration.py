import json
import sqlite3

import pytest

from app import db
from app.cli import link_user
from app.legacy import migrate
from app.models import DietGoal, FoodLog, User, WeightEntry

SCHEMA = """
CREATE TABLE user(id INTEGER PRIMARY KEY, username, email, password_hash);
CREATE TABLE diet_goal(id INTEGER PRIMARY KEY, user_id, calories_target, protein_g_target, carbs_g_target,
  fat_g_target, fiber_g_target, goal_weight, created_at, notes);
CREATE TABLE weight_entry(id INTEGER PRIMARY KEY, user_id, date, weight, created_at);
CREATE TABLE recipe(id INTEGER PRIMARY KEY, name, servings, calories, protein_g, carbs_g, fat_g, fiber_g);
CREATE TABLE ingredient(id INTEGER PRIMARY KEY, recipe_id, name, quantity);
CREATE TABLE tag(id INTEGER PRIMARY KEY, name);
CREATE TABLE recipe_tags(recipe_id, tag_id);
CREATE TABLE recipe_rating(user_id, recipe_id, rating);
CREATE TABLE menu_entry(id INTEGER PRIMARY KEY, user_id, date, meal_type, recipe_id, servings, adhoc_name,
  adhoc_calories, adhoc_protein_g, adhoc_carbs_g, adhoc_fat_g, adhoc_fiber_g);
CREATE TABLE menu_entry_share(entry_id, user_id);
CREATE TABLE usda_cache(key, data);
INSERT INTO user VALUES(1,'ann','a@example.test','HASH'),(2,'bob',NULL,'HASH');
INSERT INTO diet_goal VALUES(1,1,2000,150,200,60,30,170,'2026-01-01',NULL);
INSERT INTO weight_entry VALUES(1,1,'2026-01-02',180,'2026-01-02 10:00:00.000000');
INSERT INTO recipe VALUES(1,'Chili',6,400,30,20,10,8);
INSERT INTO ingredient VALUES(1,1,'beans','1 can');
INSERT INTO menu_entry VALUES(1,1,'2026-01-03','dinner',1,2,NULL,NULL,NULL,NULL,NULL,NULL);
INSERT INTO menu_entry VALUES(2,1,'2026-01-03','snack',NULL,1,'Bar',200,10,20,8,NULL);
INSERT INTO menu_entry_share VALUES(1,2);
"""


@pytest.fixture
def old_db(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.commit()
    conn.close()
    return path


def test_migration_and_linking(app, old_db, tmp_path):
    before = old_db.read_bytes()
    report = migrate(old_db, tmp_path / "data" / "recipes-export.json")
    assert (report["users"], report["food_log rows"], report["recipes exported"]) == (2, 3, 1)
    export = json.loads((tmp_path / "data" / "recipes-export.json").read_text())
    assert export[0]["ingredients"][0]["name"] == "beans"
    assert old_db.read_bytes() == before

    ann = User.query.filter_by(authelia_username="legacy:ann").one()
    mine = FoodLog.query.filter_by(user_id=ann.id).order_by(FoodLog.id).all()
    assert [(r.source, r.kcal, r.planned_servings) for r in mine] == [("legacy", 400, 2), ("adhoc", 200, 1)]
    bob = User.query.filter_by(authelia_username="legacy:bob").one()
    assert FoodLog.query.filter_by(user_id=bob.id).count() == 1  # the shared dinner

    link_user("ann", "ann")
    assert ann.authelia_username == "ann"

    signed_in = User(authelia_username="robert")
    db.session.add(signed_in)
    db.session.commit()
    link_user("bob", "robert")
    assert FoodLog.query.filter_by(user_id=signed_in.id).count() == 1
    assert User.query.count() == 2
    assert DietGoal.query.one().user_id == ann.id and WeightEntry.query.one().weight == 180


def test_migration_refuses_a_used_database(app, old_db, tmp_path, make_user):
    make_user()
    with pytest.raises(SystemExit):
        migrate(old_db, tmp_path / "x.json")
