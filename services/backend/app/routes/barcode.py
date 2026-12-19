from datetime import timedelta

from flask import Blueprint

from app import ApiError, db
from app.models import BarcodeCache, utcnow
from app.off import lookup
from app.routes import util

bp = Blueprint("barcode", __name__)


def clean_code(code):
    code = str(code or "").strip()
    if not (code.isascii() and code.isdigit() and 6 <= len(code) <= 14):
        raise ApiError("A barcode is 6 to 14 digits")
    return code


def as_dict(row):
    return {"barcode": row.barcode, "found": row.found, "source": row.source, "name": row.name,
            "brand": row.brand, "serving_g": row.serving_g, "per_100g": row.per_100g,
            "per_serving": row.per_serving}


@bp.get("/<code>")
def get(code):
    return as_dict(lookup(clean_code(code)))


@bp.post("/<code>")
def save(code):
    """Manual values, shared by the household, so that the next scan works."""
    code, data = clean_code(code), util.body()
    name = str(data.get("name") or "").strip()[:200]
    if not name:
        raise ApiError("name is required")
    basis = data.get("per", "serving")
    if basis not in ("serving", "100g"):
        raise ApiError("per must be serving or 100g")
    values = util.macros(data, required=("kcal",))
    serving = util.number(data.get("serving_g"), "serving_g", low=0.1, optional=True)

    def scaled(factor):
        return {m: v * factor if v is not None else None for m, v in values.items()}

    row = db.session.get(BarcodeCache, code) or BarcodeCache(barcode=code)
    row.source, row.found, row.name = "manual", True, name
    row.brand, row.serving_g = str(data.get("brand") or "")[:200], serving
    if basis == "serving":
        row.per_serving, row.per_100g = values, scaled(100 / serving) if serving else None
    else:
        row.per_100g, row.per_serving = values, scaled(serving / 100) if serving else None
    row.fetched_at, row.expires_at = utcnow(), None
    db.session.add(row)
    db.session.commit()
    return as_dict(row), 201
