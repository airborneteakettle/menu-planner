from flask import Blueprint, current_app, g

from app import db
from app.models import SyncState
from app.sync import sync_user, today_for

bp = Blueprint("me", __name__)


def iso(moment):
    return moment.isoformat() + "Z" if moment else None


@bp.get("/me")
def me():
    u = g.user
    state = db.session.get(SyncState, u.id)
    return {
        "username": u.authelia_username, "name": u.display_name, "email": u.email,
        "logout_url": current_app.config["AUTHELIA_LOGOUT_URL"],
        "tandoor_url": current_app.config["TANDOOR_PUBLIC_URL"],
        "tandoor_linked": bool(u.tandoor_token), "timezone": u.timezone,
        "count_shared_meals": u.count_shared_meals, "water_unit": u.water_unit, "today": today_for(u).isoformat(),
        "last_synced_at": iso(state.last_success_at) if state else None,
        "last_error": state.last_error if state else None,
    }


@bp.post("/sync")
def sync():
    return sync_user(g.user, throttle=True)
