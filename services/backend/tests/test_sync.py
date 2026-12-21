from datetime import datetime, timedelta, timezone

from app import db
from app.models import FoodLog, MealTypeMap, SyncState, TandoorRecipeCache
from app.sync import local_date, sync_user
from tests.fakes import plan, recipe

NOW = datetime(2026, 3, 10, 18, 0, tzinfo=timezone.utc)
TODAY, YDAY, TMRW = "2026-03-10", "2026-03-09", "2026-03-11"


def rows(user):
    return {r.tandoor_mealplan_id: r for r in FoodLog.query.filter_by(user_id=user.id)}


def test_new_entry(app, make_user, tandoor):
    u = make_user()
    tandoor.plans = [plan(1, TODAY, servings=10.0)]
    assert sync_user(u, now=NOW)["added"] == 1
    r = rows(u)[1]
    assert (r.planned_servings, r.tandoor_servings, r.kcal, r.protein_g) == (1, 10, 500, 25)
    assert (r.source, r.meal_slot, r.nutrition_source, r.fiber_g) == ("tandoor", "dinner", "tandoor", None)
    start = next(p for path, p in tandoor.calls if path == "/api/meal-plan/")
    assert start == {"from_date": "2026-01-09"}


def test_change_keeps_eaten_and_status(app, make_user, tandoor):
    u = make_user()
    tandoor.plans = [plan(1, TODAY)]
    sync_user(u, now=NOW)
    r = rows(u)[1]
    r.eaten_servings, r.status = 2, "eaten"
    db.session.commit()
    tandoor.plans = [plan(1, TMRW, meal=(9, "Lunch"))]
    sync_user(u, now=NOW)
    r = rows(u)[1]
    assert (str(r.date), r.meal_slot, r.eaten_servings, r.status) == (TMRW, "lunch", 2, "eaten")


def test_removed_untouched_deleted_edited_orphaned(app, make_user, tandoor):
    u = make_user()
    tandoor.plans = [plan(1, TODAY), plan(2, TMRW)]
    sync_user(u, now=NOW)
    rows(u)[2].status = "skipped"
    db.session.commit()
    tandoor.plans = []
    result = sync_user(u, now=NOW)
    assert (result["removed"], result["orphaned"]) == (1, 1)
    assert list(rows(u)) == [2] and rows(u)[2].orphaned


def test_past_days_are_frozen_but_yesterday_can_be_added(app, make_user, tandoor):
    u = make_user()
    tandoor.plans = [plan(1, TODAY)]
    sync_user(u, now=NOW)
    tandoor.recipes[1] = recipe(1, kcal=8000, updated="v2")
    changed = plan(1, TODAY)
    changed["recipe"]["updated_at"] = "v2"
    tandoor.plans = [changed, plan(2, "2026-03-10"), plan(3, "2026-03-07")]
    later = NOW + timedelta(days=1)
    sync_user(u, now=later)
    assert rows(u)[1].kcal == 500 and 3 not in rows(u)
    assert str(rows(u)[2].date) == TODAY  # first seen as "yesterday"
    tandoor.plans = []
    sync_user(u, now=later)
    assert set(rows(u)) == {1, 2}


def test_own_and_shared_for_two_users(app, make_user, tandoor):
    ann, bob = make_user("ann", 3), make_user("bob", 4)
    tandoor.plans = [plan(1, TODAY, created_by=3), plan(2, TODAY, created_by=4)]
    sync_user(ann, now=NOW)
    sync_user(bob, now=NOW)
    assert {k: v.source for k, v in rows(ann).items()} == {1: "tandoor", 2: "tandoor_shared"}
    assert {k: v.source for k, v in rows(bob).items()} == {1: "tandoor_shared", 2: "tandoor"}


def test_meal_type_mapping_is_per_user_and_falls_back_to_name(app, make_user, tandoor):
    ann, bob = make_user("ann", 3), make_user("bob", 4)
    db.session.add(MealTypeMap(user_id=ann.id, tandoor_meal_type_id=2, meal_slot="snack", name="Dinner"))
    db.session.commit()
    tandoor.plans = [plan(1, TODAY), plan(2, TODAY, created_by=4, meal=(77, "Dinner"))]
    sync_user(ann, now=NOW)
    sync_user(bob, now=NOW)
    assert [r.meal_slot for r in rows(ann).values()] == ["snack", "snack"]
    assert [r.meal_slot for r in rows(bob).values()] == ["dinner", "dinner"]


def test_time_zone_dates(app, make_user, tandoor):
    from zoneinfo import ZoneInfo
    chicago = ZoneInfo("America/Chicago")
    assert str(local_date("2026-03-11T00:30:00-04:00", chicago)) == TODAY
    assert str(local_date("2026-03-11T01:00:00-05:00", chicago)) == TMRW
    assert str(local_date("2026-03-11T02:00:00Z", chicago)) == TODAY
    u = make_user()
    tandoor.plans = [plan(1, TMRW, hour="00:30:00-04:00")]
    sync_user(u, now=NOW)
    assert str(rows(u)[1].date) == TODAY


def test_multi_day_counts_on_every_day_and_keeps_going(app, make_user, tandoor):
    u = make_user()
    tandoor.plans = [plan(1, TODAY, to="2026-03-13")]
    days = lambda: sorted(str(r.date) for r in FoodLog.query.filter_by(user_id=u.id))
    assert sync_user(u, now=NOW)["added"] == 4
    assert days() == ["2026-03-10", "2026-03-11", "2026-03-12", "2026-03-13"]
    # Days later the entry has begun in the past: nothing is added twice or removed.
    result = sync_user(u, now=NOW + timedelta(days=2))
    assert (result["added"], result["removed"]) == (0, 0) and len(days()) == 4
    # Shortened in Tandoor: the days no longer covered go, past days stay.
    tandoor.plans = [plan(1, TODAY, to="2026-03-12")]
    sync_user(u, now=NOW + timedelta(days=2))
    assert days() == ["2026-03-10", "2026-03-11", "2026-03-12"]


def test_entry_ending_past_the_window_is_synced(app, make_user, tandoor):
    u = make_user()
    long = plan(1, TODAY)
    long["to_date"] = (NOW + timedelta(days=30)).isoformat()
    tandoor.plans = [long]
    assert sync_user(u, now=NOW)["added"] == 31  # every day it covers


def test_partial_recipe_is_missing_and_unreadable_recipe_does_not_stop_sync(app, make_user, tandoor):
    u = make_user()
    tandoor.recipes = {1: recipe(1, missing=True)}
    tandoor.plans = [plan(1, TODAY), plan(2, TODAY, rid=99)]
    assert sync_user(u, now=NOW)["status"] == "ok"
    assert all(r.kcal is None and r.nutrition_source == "missing" for r in rows(u).values())


def test_incomplete_recipe_is_rechecked_on_the_next_sync(app, make_user, tandoor):
    u = make_user()
    tandoor.recipes[1] = recipe(1, kcal=None)
    tandoor.plans = [plan(1, TODAY)]
    sync_user(u, now=NOW)
    assert rows(u)[1].kcal is None
    tandoor.recipes[1] = recipe(1, kcal=4000)  # a food was fixed; updated_at is unchanged
    sync_user(u, now=NOW)
    assert rows(u)[1].kcal == 1000


def test_recipe_cache_refetches_only_when_changed_or_old(app, make_user, tandoor):
    u = make_user()
    tandoor.plans = [plan(1, TODAY)]
    fetches = lambda: sum(p == "/api/recipe/1/" for p, _ in tandoor.calls)
    sync_user(u, now=NOW)
    sync_user(u, now=NOW)
    assert fetches() == 1
    db.session.get(TandoorRecipeCache, 1).fetched_at -= timedelta(days=2)
    sync_user(u, now=NOW)
    assert fetches() == 2
    tandoor.plans[0]["recipe"]["updated_at"] = "v2"
    sync_user(u, now=NOW)
    assert fetches() == 3


def test_failure_keeps_rows_records_error_and_throttles(app, make_user, tandoor):
    u = make_user()
    tandoor.plans = [plan(1, TODAY)]
    sync_user(u, now=NOW)
    tandoor.down = True
    assert sync_user(u, now=NOW)["status"] == "error"
    assert len(rows(u)) == 1 and "unreachable" in db.session.get(SyncState, u.id).last_error
    assert sync_user(u, throttle=True, now=NOW)["status"] == "skipped"


def test_moved_meal_survives_sync_and_is_kept_when_removed(app, make_user, tandoor):
    u = make_user()
    tandoor.plans = [plan(1, TODAY)]
    sync_user(u, now=NOW)
    r = rows(u)[1]
    r.meal_slot, r.meal_moved = "lunch", True
    db.session.commit()
    tandoor.plans = [plan(1, TODAY, meal=(9, "Breakfast"))]
    sync_user(u, now=NOW)
    assert rows(u)[1].meal_slot == "lunch"
    tandoor.plans = []
    sync_user(u, now=NOW)
    assert rows(u)[1].orphaned
