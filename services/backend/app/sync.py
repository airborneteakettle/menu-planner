"""Copy each user's Tandoor meal plan into food_log. Reads from Tandoor only."""
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app import ApiError, db
from app.models import (MACROS, SLOTS, FoodLog, MealTypeMap, SyncState, TandoorRecipeCache, utcnow)
from app.nutrition import recipe_macros
from app.tandoor import TandoorError, client_for

log = logging.getLogger(__name__)
THROTTLE = timedelta(minutes=5)
CACHE_TTL = timedelta(hours=24)  # editing a food may not bump the recipe's updated_at
AHEAD = timedelta(days=31)
LOOKBACK = timedelta(days=60)  # a multi-day entry that began longer ago than this is not seen


def today_for(user, now=None):
    zone = ZoneInfo(user.timezone)
    return (now or datetime.now(zone)).astimezone(zone).date()


def local_date(value, zone):
    """A Tandoor date-time as a calendar day in the user's zone."""
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return (moment.astimezone(zone) if moment.tzinfo else moment).date()


def guess_slot(name):
    name = (name or "").lower()
    return next((s for s in SLOTS if s in name), "snack")


class SlotResolver:
    """A user's mapping by meal type id; shared entries use other people's types, so also by name."""

    def __init__(self, user):
        rows = MealTypeMap.query.filter_by(user_id=user.id).all()
        self.by_id = {r.tandoor_meal_type_id: r.meal_slot for r in rows}
        self.by_name = {r.name.lower(): r.meal_slot for r in rows if r.name}

    def __call__(self, meal_type):
        return (self.by_id.get(meal_type.get("id"))
                or self.by_name.get((meal_type.get("name") or "").lower())
                or guess_slot(meal_type.get("name")))


class Recipes:
    def __init__(self, client):
        self.client, self.types, self.done = client, None, {}

    def get(self, overview):
        rid = overview["id"]
        if rid in self.done:
            return self.done[rid]
        cached = db.session.get(TandoorRecipeCache, rid)
        incomplete = cached and any(getattr(cached, m) is None for m in ("kcal", "protein_g", "carbs_g", "fat_g"))
        if (not cached or incomplete  # so that fixing a food in Tandoor shows up on the next sync
                or cached.updated_at != overview.get("updated_at") or utcnow() - cached.fetched_at > CACHE_TTL):
            cached = self._fetch(rid, cached)
        self.done[rid] = cached
        return cached

    def _fetch(self, rid, cached):
        if self.types is None:
            self.types = self.client.all("/api/property-type/")
        try:
            recipe = self.client.get(f"/api/recipe/{rid}/")
        except TandoorError as e:
            if e.status in (403, 404):  # private or deleted; the rest of the plan still syncs
                return None
            raise
        cached = cached or TandoorRecipeCache(recipe_id=rid)
        cached.name, cached.servings = recipe["name"][:200], recipe.get("servings")
        cached.updated_at, cached.fetched_at = recipe.get("updated_at"), utcnow()
        for macro, value in recipe_macros(recipe, self.types).items():
            setattr(cached, macro, value)
        db.session.add(cached)
        return cached


def state_for(user):
    state = db.session.get(SyncState, user.id)
    if not state:
        state = SyncState(user_id=user.id)
        db.session.add(state)
    return state


def sync_user(user, throttle=False, now=None):
    """Return {"status": ok|skipped|error}. A failure keeps every existing row."""
    state = state_for(user)
    if throttle and state.last_started_at and utcnow() - state.last_started_at < THROTTLE:
        return {"status": "skipped"}
    state.last_started_at = utcnow()
    db.session.commit()
    try:
        counts = _sync(user, today_for(user, now))
        state.last_success_at, state.last_error = utcnow(), None
        db.session.commit()
        return {"status": "ok", **counts}
    except Exception as e:
        db.session.rollback()
        message = str(e) if isinstance(e, (TandoorError, ApiError)) else f"Sync failed ({type(e).__name__})"
        if not isinstance(e, (TandoorError, ApiError)):
            log.exception("sync failed for user %s", user.id)
        state = state_for(user)
        state.last_error = message[:500]
        db.session.commit()
        return {"status": "error", "error": message}


def _sync(user, today):
    client = client_for(user)
    if user.tandoor_user_id is None:
        user.tandoor_user_id = client.user_id()
    zone = ZoneInfo(user.timezone)
    start, end = today - timedelta(days=1), today + AHEAD
    # Tandoor filters on the day an entry begins, so look back for entries still running. No
    # to_date: Tandoor drops every entry that *ends* after it.
    plans = client.all("/api/meal-plan/", from_date=(today - LOOKBACK).isoformat())
    slot_of, recipes = SlotResolver(user), Recipes(client)
    existing = {}  # meal plan id -> {date: row}
    for r in FoodLog.query.filter(FoodLog.user_id == user.id, FoodLog.tandoor_mealplan_id.isnot(None)):
        existing.setdefault(r.tandoor_mealplan_id, {})[r.date] = r
    seen, counts = set(), {"added": 0, "updated": 0, "removed": 0, "orphaned": 0}

    for plan in plans:
        first = local_date(plan["from_date"], zone)
        last = max(first, local_date(plan.get("to_date") or plan["from_date"], zone))
        days = [first + timedelta(days=n) for n in range((min(last, end) - first).days + 1)]
        rows = existing.get(plan["id"], {})
        if first == last and len(rows) == 1 and first not in rows:
            # A one-day entry that was moved keeps its row, and with it what was eaten.
            old, row = next(iter(rows.items()))
            if old >= today and start <= first <= end:
                rows = existing[plan["id"]] = {first: row}
        for day in days:
            seen.add((plan["id"], day))
            row = rows.get(day)
            if row is not None and row.date < today:
                continue  # past days are frozen
            if row is None and not start <= day <= end:
                continue
            is_new = row is None
            if is_new:
                row = FoodLog(user_id=user.id, tandoor_mealplan_id=plan["id"], planned_servings=1.0)
            _fill(row, plan, day, user, slot_of, recipes)
            if is_new:
                db.session.add(row)
            counts["added" if is_new else "updated"] += 1

    for plan_id, rows in existing.items():
        for row in rows.values():
            if (plan_id, row.date) in seen or not today <= row.date <= end:
                continue
            if row.untouched():
                db.session.delete(row)
                counts["removed"] += 1
            else:
                row.orphaned = True
                counts["orphaned"] += 1
    return counts


def _fill(row, plan, day, user, slot_of, recipes):
    overview = plan.get("recipe")
    cached = recipes.get(overview) if overview else None
    row.date = day
    if not row.meal_moved:
        row.meal_slot = slot_of(plan.get("meal_type") or {})
    row.source = "tandoor" if plan["created_by"] == user.tandoor_user_id else "tandoor_shared"
    row.name = ((overview or {}).get("name") or plan.get("title") or plan.get("recipe_name") or "Untitled")[:200]
    row.tandoor_recipe_id = overview["id"] if overview else None
    row.tandoor_servings = plan.get("servings")
    for macro in MACROS:
        setattr(row, macro, getattr(cached, macro) if cached else None)
    row.nutrition_source = "tandoor" if row.kcal is not None else "missing"
    row.orphaned, row.synced_at = False, utcnow()
