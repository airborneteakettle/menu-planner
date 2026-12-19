import math
from datetime import date

from flask import request

from app import ApiError
from app.models import MACROS, SLOTS


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Send a JSON object")
    return data


def number(value, name, low=0.0, high=100000.0, optional=False):
    if value in (None, "") and optional:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ApiError(f"{name} must be a number")
    if not math.isfinite(out) or not low <= out <= high:
        raise ApiError(f"{name} must be between {low:g} and {high:g}")
    return out


def day(value, default=None):
    if not value and default:
        return default
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ApiError("date must be YYYY-MM-DD")


def slot(value):
    if value not in SLOTS:
        raise ApiError("meal_slot must be one of " + ", ".join(SLOTS))
    return value


def macros(data, required=()):
    return {m: number(data.get(m), m, optional=m not in required) for m in MACROS}
