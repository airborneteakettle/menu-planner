from datetime import timedelta

from flask import Blueprint, g, request

from app import ApiError, db
from app.models import WaterEntry
from app.routes import util
from app.sync import today_for

bp = Blueprint("water", __name__)
ML_PER_OZ = 29.5735


@bp.get("")
def get_day():
    """The drinks of one day, and the daily totals of the 7 days that end on it."""
    on = util.day(request.args.get("date"), today_for(g.user))
    start = on - timedelta(days=6)
    rows = WaterEntry.query.filter(WaterEntry.user_id == g.user.id, WaterEntry.date.between(start, on)) \
        .order_by(WaterEntry.created_at).all()
    days = {(start + timedelta(days=i)).isoformat(): 0.0 for i in range(7)}
    for r in rows:
        days[r.date.isoformat()] += r.ml
    logged = [ml for ml in days.values() if ml > 0]
    return {"date": on.isoformat(), "entries": [r.to_dict() for r in rows if r.date == on],
            "total_ml": days[on.isoformat()], "week": [{"date": d, "ml": ml} for d, ml in days.items()],
            "average_ml": sum(logged) / len(logged) if logged else None}


@bp.post("")
def add():
    data = util.body()
    on = util.day(data.get("date"), today_for(g.user))
    if on > today_for(g.user):
        raise ApiError("Water can't be logged for a future day")
    unit = data.get("unit", "ml")
    if unit not in ("oz", "ml"):
        raise ApiError("unit must be oz or ml")
    amount = util.number(data.get("amount"), "amount", low=0.01, high=10000)
    ml = amount * ML_PER_OZ if unit == "oz" else amount
    if ml > 5000:
        raise ApiError("That is more than 5 litres in one drink")
    row = WaterEntry(user_id=g.user.id, date=on, ml=round(ml, 1))
    db.session.add(row)
    db.session.commit()
    return row.to_dict(), 201


@bp.delete("/<int:entry_id>")
def delete(entry_id):
    row = WaterEntry.query.filter_by(id=entry_id, user_id=g.user.id).first_or_404()
    db.session.delete(row)
    db.session.commit()
    return "", 204
