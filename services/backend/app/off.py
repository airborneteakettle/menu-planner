"""Open Food Facts product lookup by barcode, cached and rate limited."""
import threading
import time
from collections import deque
from datetime import timedelta

import requests
from flask import current_app

from app import ApiError, db
from app.models import BarcodeCache, utcnow

# Pinned below v3.5, which changes the nutrition structure.
PATH = "/api/v3.4/product/{}"
FIELDS = "product_name,brands,serving_quantity,serving_quantity_unit,nutriments"
OFF_KEYS = {"kcal": "energy-kcal", "protein_g": "proteins", "carbs_g": "carbohydrates",
            "fat_g": "fat", "fiber_g": "fiber"}
LIMIT, WINDOW = 15, 60  # product reads per minute per IP
_calls, _lock = deque(), threading.Lock()


def _take_slot():
    with _lock:
        now = time.monotonic()
        while _calls and now - _calls[0] > WINDOW:
            _calls.popleft()
        if len(_calls) >= LIMIT:
            raise ApiError("Too many barcode lookups. Wait a minute and try again.", 429)
        _calls.append(now)


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _macros(nutriments, suffix):
    out = {m: _number(nutriments.get(f"{key}_{suffix}")) for m, key in OFF_KEYS.items()}
    if out["kcal"] is None and (kj := _number(nutriments.get(f"energy_{suffix}"))) is not None:
        out["kcal"] = kj / 4.184
    return out


def parse(product):
    nutriments = product.get("nutriments") or {}
    serving = _number(product.get("serving_quantity")) or None
    per_100g, per_serving = _macros(nutriments, "100g"), _macros(nutriments, "serving")
    for m, v in per_100g.items():
        if per_serving[m] is None and v is not None and serving:
            per_serving[m] = v * serving / 100
    return {"name": (product.get("product_name") or "")[:200], "brand": (product.get("brands") or "")[:200],
            "serving_g": serving, "per_100g": per_100g, "per_serving": per_serving}


def lookup(code):
    """Return the cache row for a barcode, asking Open Food Facts if it is missing or stale."""
    row = db.session.get(BarcodeCache, code)
    if row and (row.expires_at is None or row.expires_at > utcnow()):
        return row
    _take_slot()
    cfg = current_app.config
    try:
        r = requests.get(cfg["OFF_URL"] + PATH.format(code), params={"fields": FIELDS},
                         headers={"User-Agent": cfg["OFF_USER_AGENT"]}, timeout=10)
        body = r.json()
    except (requests.RequestException, ValueError):
        raise ApiError("Open Food Facts did not answer. Use Quick add.", 502)
    not_found = (body.get("result") or {}).get("id") == "product_not_found"
    if not not_found and (r.status_code != 200 or not body.get("product")):
        raise ApiError(f"Open Food Facts returned HTTP {r.status_code}", 502)
    row = row or BarcodeCache(barcode=code)
    row.source, row.found, row.fetched_at = "off", not not_found, utcnow()
    row.expires_at = utcnow() + timedelta(days=1 if not_found else 30)
    data = {} if not_found else parse(body["product"])
    for field in ("name", "brand", "serving_g", "per_100g", "per_serving"):
        setattr(row, field, data.get(field))
    db.session.add(row)
    db.session.commit()
    return row
